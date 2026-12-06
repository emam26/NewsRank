import React from 'react'
import ReactDOM from 'react-dom/client'

// Keep the marketing page and the existing application in separate bundles.
// Full-page links let Vite serve each route directly without sharing global CSS.
const path = window.location.pathname.replace(/\/+$/, '')
const reader = path === '/reader'
const auth = path === '/login' || path === '/signup'
const root = ReactDOM.createRoot(document.getElementById('root')!)
if (reader) document.title = 'NewsRank — The daily brief'
void (reader ? import('./ReaderPage') : auth ? import('./AuthPage') : import('./LandingPage')).then(({ default: Page }) => {
  root.render(<React.StrictMode><Page /></React.StrictMode>)
})
