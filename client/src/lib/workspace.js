// Calls to the private workspace. Every request carries a fresh login token.
const PATH = '/api/workspace'

export async function request(getToken, path = '', options = {}) {
  let response
  try {
    const token = await getToken()
    response = await fetch(PATH + path, { ...options, headers: { ...options.headers, Authorization: `Bearer ${token}` } })
  } catch (error) {
    throw new Error('The connection was lost. Check your network.', { cause: error })
  }
  if (response.ok) return response
  const body = await response.json().catch(() => null)
  throw new Error(typeof body?.detail === 'string' ? body.detail : response.status === 413 ? 'This file is too large.' : 'That did not work. Please try again.')
}

export const load = getToken => request(getToken).then(r => r.json())
export const addFile = (getToken, file) => request(getToken, `/files?name=${encodeURIComponent(file.name)}`, { method: 'POST', body: file, headers: { 'Content-Type': 'application/octet-stream' } }).then(r => r.json())
export const post = (getToken, path, body) => request(getToken, path, { method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } })
export const explore = (getToken, table, view, signal) => request(getToken, '/explore', { method: 'POST', body: JSON.stringify({ table, view }), headers: { 'Content-Type': 'application/json' }, signal }).then(r => r.json())
export const stocks = getToken => request(getToken, '/stocks').then(r => r.json())
export const addKey = (getToken, name) => post(getToken, '/keys', { name }).then(r => r.json())
export const look = (getToken, address, trust) => post(getToken, '/connections/look', { address, trust }).then(r => r.json())
export const tablesOf = (getToken, id) => request(getToken, `/connections/${id}/tables`).then(r => r.json())
export const changeTables = (getToken, id, tables) => request(getToken, `/connections/${id}/tables`, { method: 'PUT', body: JSON.stringify({ tables }), headers: { 'Content-Type': 'application/json' } })
export const sync = (getToken, id) => request(getToken, `/connections/${id}/sync`, { method: 'POST' }).then(r => r.json())
export const remove = (getToken, path, id) => request(getToken, `${path}/${id}`, { method: 'DELETE' })
export const removeAll = getToken => request(getToken, '', { method: 'DELETE' })

// The tab opens right away, because browsers block windows that open after a download.
export async function openPdf(getToken, id, page) {
  const tab = window.open('', '_blank')
  if (tab) tab.opener = null
  try {
    const bytes = await (await request(getToken, `/files/${id}`)).arrayBuffer()
    const url = URL.createObjectURL(new Blob([bytes], { type: 'application/pdf' }))
    if (tab) tab.location.replace(`${url}#page=${page}`)
    setTimeout(() => URL.revokeObjectURL(url), 60000)
  } catch (error) {
    tab?.close()
    throw error
  }
}
