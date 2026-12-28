"""Read-only Google and WordPress sync. Database leases coordinate API replicas."""

import asyncio
import base64
import hashlib
import json
import logging
import secrets
from datetime import timedelta
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, select, update
from sqlalchemy.exc import SQLAlchemyError

from config import settings
from models.marketing import MarketingFlow, MarketingLink
from services.marketing_data import analytics, fetch_csv, origin, read, wordpress
from utils.time import utc_now

log = logging.getLogger(__name__)
SCOPES = {
    "gsc": "https://www.googleapis.com/auth/webmasters.readonly",
    "ga4": "https://www.googleapis.com/auth/analytics.readonly",
}
TOKEN = "https://oauth2.googleapis.com/token"
RECONNECT = "Access expired or permission denied. Reconnect this account."
RETRY = "Could not refresh this source. The next sync will retry."
LEASE = timedelta(minutes=10)


def key_ready():
    try:
        Fernet(settings.connector_key or "")
        return True
    except (TypeError, ValueError):
        return False


def google_ready():
    try:
        uri = urlsplit(settings.google_redirect_uri or "")
        valid = uri.scheme == "https" or (
            uri.scheme == "http" and uri.hostname in ("localhost", "127.0.0.1")
        )
        return bool(
            key_ready()
            and settings.google_client_id
            and settings.google_client_secret
            and valid
            and uri.hostname
            and uri.path == "/search"
            and not uri.query
            and not uri.fragment
            and not uri.username
            and not uri.password
        )
    except ValueError:
        return False


def sites():
    approved = set()
    for url in settings.wordpress_origins.split(","):
        if url.strip():
            try:
                approved.add(origin(url.strip()))
            except ValueError:
                log.warning("Ignoring invalid origin in CSIP_WORDPRESS_ORIGINS")
    return sorted(approved)


def seal(binding, payload):
    raw = json.dumps([binding, payload], allow_nan=False).encode()
    return Fernet(settings.connector_key).encrypt(raw).decode()


def unseal(binding, ciphertext):
    actual, value = json.loads(Fernet(settings.connector_key).decrypt(ciphertext))
    if actual != binding:
        raise InvalidToken
    return value


def authorization_url(provider, state, verifier):
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
        {
            "client_id": settings.google_client_id,
            "redirect_uri": settings.google_redirect_uri,
            "response_type": "code",
            "access_type": "offline",
            "scope": SCOPES[provider],
            "prompt": "consent select_account",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
        }
    )


def client(**kwargs):
    return httpx.Client(timeout=20, trust_env=False, follow_redirects=False, **kwargs)


def tokens(http, **data):
    if not google_ready():
        raise PermissionError
    result, _ = read(
        http,
        "POST",
        TOKEN,
        data={
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            **data,
        },
    )
    if not isinstance(result.get("access_token"), str) or not result["access_token"]:
        raise PermissionError
    return result


def exchange(provider, code, verifier):
    with client() as http:
        result = tokens(
            http,
            grant_type="authorization_code",
            code=code,
            code_verifier=verifier,
            redirect_uri=settings.google_redirect_uri,
        )
        if (
            not result.get("refresh_token")
            or SCOPES[provider] not in result.get("scope", "").split()
        ):
            raise PermissionError
        headers = {"Authorization": "Bearer " + result["access_token"]}
        choices = {}
        property_names = {}
        if provider == "gsc":
            data, _ = read(
                http,
                "GET",
                "https://www.googleapis.com/webmasters/v3/sites",
                headers=headers,
            )
            for item in data.get("siteEntry", []):
                if item.get("permissionLevel") in (
                    "siteOwner",
                    "siteFullUser",
                    "siteRestrictedUser",
                ):
                    choices[item["siteUrl"]] = item["siteUrl"]
        else:
            params = {"pageSize": "200"}
            for _ in range(10):
                data, _ = read(
                    http,
                    "GET",
                    "https://analyticsadmin.googleapis.com/v1beta/accountSummaries",
                    params=params,
                    headers=headers,
                )
                for account in data.get("accountSummaries", []):
                    for prop in account.get("propertySummaries", []):
                        number = prop["property"].removeprefix("properties/")
                        if number.isdigit():
                            property_names[number] = prop['displayName']
                            choices[number] = (
                                f"{account.get('displayName', '')} / {prop['displayName']} ({number})"
                            )
                if not data.get("nextPageToken"):
                    break
                params["pageToken"] = data["nextPageToken"]
            else:
                raise ValueError("Too many accounts")
        if not choices:
            raise PermissionError
        return {"refresh": result["refresh_token"], "choices": choices, "propertyNames": property_names}


def check_wordpress(site, username, password):
    if site not in sites():
        raise PermissionError
    with client(auth=(username, password)) as http:
        user, _ = read(
            http, "GET", site + "/wp-json/wp/v2/users/me", params={"_fields": "id"}
        )
        if not isinstance(user.get("id"), int) or user["id"] <= 0:
            raise PermissionError


class StreamMismatch(ValueError):
    """The selected host is not configured on this Analytics property."""


MISMATCH = "Website does not match a GA4 web stream. Choose the correct property and host."


def web_origins(http, prop, access):
    if not prop.isascii() or not prop.isdigit():
        raise ValueError("Invalid property")
    params = {"pageSize": "200"}
    origins = set()
    for _ in range(10):
        data, _ = read(
            http, "GET",
            f"https://analyticsadmin.googleapis.com/v1beta/properties/{prop}/dataStreams",
            params=params, headers={"Authorization": "Bearer " + access},
        )
        for stream in data.get("dataStreams", []):
            if stream.get("type") != "WEB_DATA_STREAM":
                continue
            url = urlsplit(stream["webStreamData"].get("defaultUri", ""))
            if url.scheme in ("https", "http") and url.hostname:
                origins.add(origin("https://" + url.hostname))
        if not data.get("nextPageToken"):
            return sorted(origins)
        params["pageToken"] = data["nextPageToken"]
    raise ValueError("Too many data streams")


def preview_streams(prop, refresh):
    with client() as http:
        token = tokens(http, grant_type="refresh_token", refresh_token=refresh)
        return web_origins(http, prop, token["access_token"])


def binding(link):
    return [link.project_id, link.provider, link.target, link.site]


def fetch(link):
    auth = unseal(binding(link), link.credential)
    end = utc_now().date() - timedelta(days=3)
    start = end - timedelta(days=27)
    if link.provider == "wordpress":
        if link.site not in sites():
            raise PermissionError
        with client(auth=(auth["username"], auth["password"])) as http:
            snapshot = wordpress(http, link.site)
    else:
        with client() as http:
            result = tokens(
                http, grant_type="refresh_token", refresh_token=auth["refresh"]
            )
            if result.get("refresh_token"):
                auth["refresh"] = result["refresh_token"]
            with client(
                headers={"Authorization": "Bearer " + result["access_token"]}
            ) as reports:
                if link.provider == "gsc":
                    snapshot = fetch_csv(
                        reports, link.target, start, end, 1000
                    ).decode()
                else:
                    if link.site not in web_origins(reports, link.target, result["access_token"]):
                        raise StreamMismatch
                    snapshot = analytics(
                        reports,
                        link.site,
                        link.target,
                        result["access_token"],
                        start,
                        end,
                    )
                    snapshot["propertyName"] = auth.get("propertyName", "")
    if len(json.dumps(snapshot, allow_nan=False).encode()) > 2_500_000:
        raise ValueError("Report too large")
    return snapshot, seal(binding(link), auth)


async def sync_one(factory):
    now = utc_now()
    async with factory() as db:
        link = (
            await db.execute(
                select(MarketingLink)
                .where(
                    MarketingLink.enabled.is_(True),
                    MarketingLink.next_sync <= now,
                )
                .order_by(MarketingLink.next_sync)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if not link:
            return False
        lease = secrets.token_hex(16)
        link.lease = lease
        link.next_sync = now + LEASE
        await db.commit()
        db.expunge(link)
    failed = False
    try:
        snapshot, encrypted = await asyncio.wait_for(
            asyncio.to_thread(fetch, link), timeout=240
        )
    except StreamMismatch:
        failed = MISMATCH
    except (InvalidToken, PermissionError):
        failed = RECONNECT
    except httpx.HTTPStatusError as exc:
        failed = (
            RECONNECT
            if (
                exc.response.status_code in (401, 403)
                or (str(exc.request.url) == TOKEN and exc.response.status_code == 400)
            )
            else RETRY
        )
    except (
        TimeoutError,
        httpx.HTTPError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
    ):
        failed = RETRY
    now = utc_now()
    if failed:
        delay = min(360, 5 * 2 ** min(link.failures, 7))
        changes = {
            "failures": link.failures + 1,
            "error": failed,
            "next_sync": now + timedelta(minutes=delay),
            "enabled": failed not in (RECONNECT, MISMATCH),
        }
    else:
        changes = {
            "synced_at": now,
            "next_sync": now + timedelta(days=1),
            "error": None,
            "failures": 0,
            "snapshot": snapshot,
            "credential": encrypted,
        }
    async with factory() as db:
        await db.execute(
            update(MarketingLink)
            .where(
                MarketingLink.project_id == link.project_id,
                MarketingLink.provider == link.provider,
                MarketingLink.lease == lease,
            )
            .values(lease=None, **changes)
        )
        await db.commit()
    return True


async def run_scheduler(factory):
    while True:
        try:
            async with factory() as db:
                await db.execute(
                    delete(MarketingFlow).where(MarketingFlow.expires < utc_now())
                )
                await db.commit()
            if settings.connector_scheduler and await sync_one(factory):
                continue
        except SQLAlchemyError:
            log.error("Marketing scheduler database unavailable")
        except Exception as exc:  # noqa: BLE001  Keep the scheduler alive without logging provider data.
            log.error("Marketing scheduler failed (%s)", type(exc).__name__)
        await asyncio.sleep(10 if settings.connector_scheduler else 60)
