import { createContext } from 'react';

// Hosted deployments supply their own generation credentials.
export const GenerationEnabled = createContext(true);
export const generationHint = 'AI generation is off. The workspace owner can enable it in Settings under AI generation.';
