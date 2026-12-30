async function parseError(response: Response): Promise<string> {
  const data = (await response.json().catch(() => ({}))) as {
    detail?: unknown
    message?: unknown
  }
  const detail = data.detail ?? data.message ?? response.statusText
  if (response.status === 502 || detail === "Bad Gateway") {
    return "Сервер API временно недоступен"
  }
  return typeof detail === "string" ? detail : JSON.stringify(detail)
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  })
  if (!response.ok) {
    throw new Error(await parseError(response))
  }
  return (await response.json()) as T
}
