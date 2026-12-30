export const day = at => new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long' }).format(new Date(at))

// Texts that connect an assistant. Without a key they lead to the demo.
export function setup(origin, key) {
  const url = `${origin}/api/mcp`
  const headers = key ? { headers: { Authorization: `Bearer ${key}` } } : {}
  return {
    command: `claude mcp add --transport http xl-ai ${url}${key ? ` --header "Authorization: Bearer ${key}"` : ''}`,
    config: JSON.stringify({ mcpServers: { 'xl-ai': { type: 'http', url, ...headers } } }, null, 2),
  }
}
