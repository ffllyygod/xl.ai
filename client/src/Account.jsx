import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ClerkProvider, OrganizationSwitcher, Show, SignIn, UserButton, useAuth, useUser } from '@clerk/react'
import Brand from './Brand'
import Workspace from './Workspace'
import * as mine from './lib/workspace'
import './account.css'

const KEY = import.meta.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY

const appearance = {
  variables: {
    colorPrimary: '#ffb48f', colorPrimaryForeground: '#211820', colorBackground: '#201e27', colorForeground: '#f6f3f1',
    colorMutedForeground: '#b5afbd', colorInput: '#2b2834', colorInputForeground: '#f6f3f1', colorNeutral: '#f6f3f1',
    colorDanger: '#ff9d85', borderRadius: '9px', fontFamily: 'inherit',
  },
}

const TITLE = 'Sign in or create an account'
const localization = {
  signIn: { start: { title: TITLE, titleCombined: TITLE, subtitle: 'With Google or your email address', subtitleCombined: 'With Google or your email address' } },
  signUp: { start: { title: TITLE, titleCombined: TITLE, subtitle: 'With Google or your email address', subtitleCombined: 'With Google or your email address' } },
}

function Mine() {
  const { getToken, userId } = useAuth()
  const agreement = `xl.ai agreed ${userId}`
  const [agreed, setAgreed] = useState(() => localStorage.getItem(agreement) === 'yes')
  const load = useCallback(() => mine.load(getToken), [getToken])
  const files = useMemo(() => ({
    agreed,
    onAgree: value => { localStorage.setItem(agreement, value ? 'yes' : 'no'); setAgreed(value) },
    add: file => mine.addFile(getToken, file),
    remove: id => mine.remove(getToken, '/files', id),
    removeAll: () => mine.removeAll(getToken),
    define: definition => mine.post(getToken, '/definitions', definition),
    removeDefinition: id => mine.remove(getToken, '/definitions', id),
    save: report => mine.post(getToken, '/reports', report),
    removeReport: id => mine.remove(getToken, '/reports', id),
  }), [agreed, agreement, getToken])
  const pdf = useCallback((document, page) => mine.openPdf(getToken, document.id, page), [getToken])
  return <Workspace load={load} path="/api/workspace/ask" token={getToken} pdf={pdf} files={files} heading="Ask about your files"
    account={<div className="account"><Link to="/demo">Demo</Link><Teams/><UserButton/></div>}/>
}

// Appears once somebody belongs to an organization. Its members share one workspace.
function Teams() {
  const { user } = useUser()
  return user?.organizationMemberships.length > 0 ? <OrganizationSwitcher afterSelectOrganizationUrl="/workspace" afterCreateOrganizationUrl="/workspace"/> : null
}

function Signed() {
  const { userId, orgId } = useAuth()
  return <Mine key={`${userId} ${orgId}`}/>
}

function Door({ children }) {
  return <main className="door"><header><Brand href="/"/><Link to="/demo">Open the demo</Link></header>
    <div><section><h1>Your own files, your own workspace</h1>
      <p>Add spreadsheets and documents, then ask across them. Only your workspace can see them, and removing a file deletes everything read from it.</p></section>{children}</div></main>
}

export default function Account() {
  const navigate = useNavigate()
  useEffect(() => { document.title = 'Your workspace, xl.ai' ; return () => { document.title = 'xl.ai' } }, [])
  if (!KEY) return <Door><p role="alert">Accounts are not set up on this server.</p></Door>
  return <ClerkProvider publishableKey={KEY} appearance={appearance} localization={localization} afterSignOutUrl="/"
    routerPush={to => navigate(to)} routerReplace={to => navigate(to, { replace: true })}>
    <Show when="signed-in"><Signed/></Show>
    <Show when="signed-out"><Door><SignIn routing="hash" withSignUp fallbackRedirectUrl="/workspace" signUpFallbackRedirectUrl="/workspace"/></Door></Show>
  </ClerkProvider>
}
