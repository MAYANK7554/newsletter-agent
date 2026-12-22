/** Call the JSON API. Pass a body to POST, or a method for anything else. */
export async function api(path, body, method = body ? "POST" : "GET") {
  let response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      ...(body && { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
    });
  } catch {
    throw new Error("The server can't be reached. Check that it is still running.");
  }
  const data = response.status === 204 ? null : await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = typeof data?.detail === "string" ? data.detail : "Check what you entered and try again.";
    throw Object.assign(new Error(message), { status: response.status });
  }
  return data;
}
