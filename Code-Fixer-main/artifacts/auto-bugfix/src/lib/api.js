const BASE_URL = import.meta.env.BASE_URL.replace(/\/$/, "");
const API_BASE = "/api";

async function request(method, path, body) {
  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (!res.ok) {
    let err;
    try {
      const data = await res.json();
      err = data.error || `Request failed: ${res.status}`;
    } catch {
      err = `Request failed: ${res.status} ${res.statusText}`;
    }
    throw new Error(err);
  }

  return res.json();
}

export async function analyzeRepo(repoUrl) {
  return request("POST", "/analyze", { repoUrl });
}

export async function getJobStatus(jobId) {
  return request("GET", `/status/${jobId}`);
}

export async function fixBugs(sourceJobId, selectedBugIds) {
  return request("POST", "/fix", { sourceJobId, selectedBugIds });
}

export function getDownloadUrl(fixJobId) {
  return `${API_BASE}/fix/${fixJobId}/download`;
}

export async function pollJobUntilDone(jobId, onProgress, intervalMs = 2000) {
  return new Promise((resolve, reject) => {
    const interval = setInterval(async () => {
      try {
        const status = await getJobStatus(jobId);
        onProgress(status);

        if (status.status === "completed" || status.status === "failed") {
          clearInterval(interval);
          if (status.status === "failed") {
            reject(new Error(status.error || "Job failed"));
          } else {
            resolve(status);
          }
        }
      } catch (err) {
        clearInterval(interval);
        reject(err);
      }
    }, intervalMs);
  });
}
