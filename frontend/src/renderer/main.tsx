import { createRoot } from 'react-dom/client'
import { desktop, reportIssue } from '../platform/desktop'
import { App } from './App'
import './styles.css'

const container = document.getElementById('root')
if (!container) {
  throw new Error('Renderer root element was not found')
}

window.desktop = desktop
window.addEventListener('error', event => reportIssue('Error', event))
window.addEventListener('unhandledrejection', () => reportIssue('UnhandledRejection'))
createRoot(container).render(<App />)
