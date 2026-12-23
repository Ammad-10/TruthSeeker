// Empty default means "same origin", so an EC2/Nginx deployment can serve
// React at / and proxy Flask at /api without hard-coded IPs or mixed content.
const DEFAULT_MODEL_API_URL = "";

export const MODEL_API_URL =
  (import.meta.env.VITE_MODEL_API_URL as string | undefined)?.replace(/\/$/, "") ||
  DEFAULT_MODEL_API_URL;

// Request body sent from the Verify page to the Flask model API.
export type VerifyPayload = {
  headline?: string;
  text: string;
  topic?: string;
  force_refresh?: boolean;
};

// Response shape returned by /api/verify. Most AI provider fields are optional
// because the backend may return only the services that are enabled.
export type ModelVerifyResponse = {
  credibility_score: number;
  verdict: string;
  label: string;
  topic?: string;
  model_score?: number;
  model_fake_pct?: number;
  gemini_score?: number;
  gemini_verdict?: string;
  gemini_confidence?: number;
  groq_score?: number;
  groq_verdict?: string;
  groq_confidence?: number;
  gemini_reasoning?: string;
  groq_reasoning?: string;
  linguistic_flags?: string[];
  inference_ms?: number;
  total_ms?: number;
};

export const verifyNews = async (payload: VerifyPayload): Promise<ModelVerifyResponse> => {
  // The frontend only knows the API contract; scoring logic stays in the backend.
  const response = await fetch(`${MODEL_API_URL}/api/verify`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });

  // Some server errors are not JSON, so fall back to an empty object safely.
  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(data.error || `Model API request failed with status ${response.status}`);
  }

  return data as ModelVerifyResponse;
};
