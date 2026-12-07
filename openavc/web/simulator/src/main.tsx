import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles.css'
import App from './App.tsx'
import { SessionGate } from './SessionGate.tsx'
import { startPersonHere } from './store/personHere'
import { keepNumbersStillOnWheel } from '../../programmer/src/api/numberBoxWheel'

// Through Remote Access, tell the session when somebody touches or types here.
startPersonHere()
// A wheel turned over a number box with the cursor in it scrolls, never steps the number.
keepNumbersStillOnWheel()

// The gate runs before App so no API call is made without a credential — the
// 401s are what used to raise the browser's own sign-in dialog.
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <SessionGate>
      <App />
    </SessionGate>
  </StrictMode>,
)
