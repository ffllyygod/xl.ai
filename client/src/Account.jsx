import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ClerkProvider, OrganizationSwitcher, Show, SignIn, UserButton, useAuth, useUser } from '@clerk/react'
import Brand from './Brand'
import Workspace from './Workspace'
import * as mine from './lib/workspace'
import { remember } from './lib/visit'
import { huntOf } from './lib/stocks'
import './account.css'

const KEY = import.meta.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY

const appearance = {
  variables: {
    colorPrimary: '#1c1922', colorPrimaryForeground: '#ffffff', colorBackground: '#ffffff', colorForeground: '#1c1922',
    colorMutedForeground: '#5b5467', colorInput: '#ffffff', colorInputForeground: '#1c1922', colorNeutral: '#1c1922',
    colorDanger: '#a8431b', borderRadius: '9px', fontFamily: 'inherit',
  },
}

const TITLE = 'Sign in or create an account'
const localization = {
  signIn: { start: { title: TITLE, titleCombined: TITLE, subtitle: 'With Google or your email address', subtitleCombined: 'With Google or your email address' } },
  signUp: { start: { title: TITLE, titleCombined: TITLE, subtitle: 'With Google or your email address', subtitleCombined: 'With Google or your email address' } },
}

function Mine({ stocks }) {
  const { getToken, userId } = useAuth()
  const agreement = `xl.ai agreed ${userId}`
  const [agreed, setAgreed] = useState(() => localStorage.getItem(agreement) === 'yes')
  const load = useCallback(async () => {
    if (!stocks) return mine.load(getToken)
    const [all, hunt] = await Promise.all([mine.load(getToken), mine.stocks(getToken).catch(error => ({ groups: [], problem: error.message }))])
    return { ...all, ...huntOf(hunt) }
  }, [getToken, stocks])
  const files = useMemo(() => ({
    agreed,
    onAgree: value => { localStorage.setItem(agreement, value ? 'yes' : 'no'); setAgreed(value) },
    add: file => mine.addFile(getToken, file),
    remove: id => mine.remove(getToken, '/files', id),
    removeAll: () => mine.removeAll(getToken),
    define: definition => mine.post(getToken, '/definitions', definition),
    removeDefinition: id => mine.remove(getToken, '/definitions', id),
    save: report => mine.post(getToken, '/reports', report),
    addKey: name => mine.addKey(getToken, name),
    look: (address, trust) => mine.look(getToken, address, trust),
    connect: connection => mine.post(getToken, '/connections', connection),
    tablesOf: id => mine.tablesOf(getToken, id),
    sync: id => mine.sync(getToken, id),
    changeTables: (id, tables) => mine.changeTables(getToken, id, tables),
    disconnect: id => mine.remove(getToken, '/connections', id),
    removeKey: id => mine.remove(getToken, '/keys', id),
    removeReport: id => mine.remove(getToken, '/reports', id),
  }), [agreed, agreement, getToken])
  const pdf = useCallback((document, page) => mine.openPdf(getToken, document.id, page), [getToken])
  const explore = useCallback((table, view, signal) => mine.explore(getToken, table, view, signal), [getToken])
  return <Workspace load={load} path="/api/workspace/ask" token={getToken} pdf={pdf} explore={explore} files={files} heading={stocks ? 'Daily stock hunt' : 'Ask about your data'}
    account={<div className="account">{stocks ? <Link to="/workspace">All your data</Link> : <Link to="/demo">See the demo</Link>}<Teams here={stocks ? '/workspace/stocks' : '/workspace'}/><UserButton/></div>}/>
}

// Appears once somebody belongs to an organization. Its members share one workspace.
function Teams({ here }) {
  const { user } = useUser()
  return user?.organizationMemberships.length > 0 ? <OrganizationSwitcher afterSelectOrganizationUrl={here} afterCreateOrganizationUrl={here}/> : null
}

function Signed({ stocks }) {
  const { userId, orgId } = useAuth()
  useEffect(() => remember(true), [])
  return <Mine stocks={stocks} key={`${userId} ${orgId}`}/>
}

// Shown to everybody who is not signed in, also right after signing out.
function SignedOut({ here }) {
  useEffect(() => remember(false), [])
  return <Door><SignIn routing="hash" withSignUp fallbackRedirectUrl={here} signUpFallbackRedirectUrl={here}/></Door>
}

function Door({ children }) {
  return <main className="door"><header><Brand href="/"/><Link to="/demo">Open the demo</Link></header>
    <div><section><h1>Your own data, your own workspace</h1>
      <p>Add spreadsheets and documents or connect a Postgres database, then ask across them. Only your workspace can see them, and removing a file deletes everything read from it.</p></section>{children}</div></main>
}

export default function Account({ stocks = false }) {
  const here = stocks ? '/workspace/stocks' : '/workspace'
  const navigate = useNavigate()
  useEffect(() => { document.title = stocks ? 'Daily stock hunt, xl.ai' : 'Your workspace, xl.ai'; return () => { document.title = 'xl.ai' } }, [stocks])
  if (!KEY) return <Door><p role="alert">Accounts are not set up on this server.</p></Door>
  return <ClerkProvider publishableKey={KEY} appearance={appearance} localization={localization} afterSignOutUrl={here}
    routerPush={to => navigate(to)} routerReplace={to => navigate(to, { replace: true })}>
    <Show when="signed-in"><Signed stocks={stocks}/></Show>
    <Show when="signed-out"><SignedOut here={here}/></Show>
  </ClerkProvider>
}
