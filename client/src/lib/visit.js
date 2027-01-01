// Remembers that somebody is signed in, so that pages without the login code can offer the workspace first.
// It only chooses which link is shown. Who may see what is decided by the server.
const KEY = 'xl.ai signed in'

export function remember(signedIn, store = globalThis.localStorage) {
  try { signedIn ? store.setItem(KEY, 'yes') : store.removeItem(KEY) } catch { /* Storage can be switched off. Then the links stay as for a new visitor. */ }
}

export function signedInBefore(store = globalThis.localStorage) {
  try { return store.getItem(KEY) === 'yes' } catch { return false }
}
