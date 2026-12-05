import { createRoot } from 'react-dom/client'
import { desktop } from '../platform/desktop'
import { App } from './App'
import './styles.css'

const container = document.getElementById('root')
if (!container) {
  throw new Error('Renderer root element was not found')
}

window.desktop = desktop
createRoot(container).render(<App />)
