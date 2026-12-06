import React from 'react'
import ReactDOM from 'react-dom/client'

// Keep the marketing page and the existing application in separate bundles.
// Full-page links let Vite serve each route directly without sharing global CSS.
const reader = window.location.pathname.replace(/\/+$/, '') === '/reader'
const root = ReactDOM.createRoot(document.getElementById('root')!)
if (reader) document.title = 'NewsRank — The daily brief'
void (reader ? import('./ReaderPage') : import('./LandingPage')).then(({ default: Page }) => {
  root.render(<React.StrictMode><Page /></React.StrictMode>)
})
