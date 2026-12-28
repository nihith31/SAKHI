// Single place for the backend URL. Builds read EXPO_PUBLIC_API_URL from
// mobile/.env (uploaded to EAS via .easignore); the fallback is used if it's unset.
export const API_URL =
  process.env.EXPO_PUBLIC_API_URL || 'https://sakhiai.up.railway.app';
