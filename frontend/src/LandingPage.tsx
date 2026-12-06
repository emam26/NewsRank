import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import './landing.css'

// Port of the approved standalone V3: preserve the original editorial design.
function LandingIcons() {
  return (
    <svg className="defs" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
    <defs>
    <symbol id="i-arrow" viewBox="0 0 24 24">
    <path d="M5 12h14m-6-6 6 6-6 6"/>
    </symbol>
    <symbol id="i-down" viewBox="0 0 24 24">
    <path d="M12 5v14m-6-6 6 6 6-6"/>
    </symbol>
    <symbol id="i-book" viewBox="0 0 24 24">
    <path d="M4 5a2 2 0 0 1 2-2h6v17H6a2 2 0 0 0-2 2V5Zm16 0a2 2 0 0 0-2-2h-6v17h6a2 2 0 0 1 2 2V5Z"/>
    </symbol>
    <symbol id="i-spark" viewBox="0 0 24 24">
    <path d="M12 2l2.4 7.6L22 12l-7.6 2.4L12 22l-2.4-7.6L2 12l7.6-2.4L12 2Z"/>
    </symbol>
    <symbol id="i-globe" viewBox="0 0 24 24">
    <circle cx="12" cy="12" r="9"/>
    <ellipse cx="12" cy="12" rx="4" ry="9"/>
    <path d="M3 12h18"/>
    </symbol>
    <symbol id="i-save" viewBox="0 0 24 24">
    <path d="M6 4h12v17l-6-4-6 4V4Z"/>
    </symbol>
    <symbol id="i-menu" viewBox="0 0 24 24">
    <path d="M4 6h16M4 12h16M4 18h16"/>
    </symbol>
    <symbol id="i-x" viewBox="0 0 24 24">
    <path d="m6 6 12 12M18 6 6 18"/>
    </symbol>
    </defs>
    </svg>
  )
}

function Header({ activeSection }: { activeSection: string }) {
  const [menuOpen, setMenuOpen] = useState(false)
  const menuButton = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    const wide = window.matchMedia('(min-width:901px)')
    const closeOnResize = (event: MediaQueryListEvent) => { if (event.matches) setMenuOpen(false) }
    const closeOnEscape = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape' && menuOpen) {
        setMenuOpen(false)
        menuButton.current?.focus()
      }
    }
    wide.addEventListener('change', closeOnResize)
    document.addEventListener('keydown', closeOnEscape)
    return () => {
      wide.removeEventListener('change', closeOnResize)
      document.removeEventListener('keydown', closeOnEscape)
    }
  }, [menuOpen])
  return (
    <header className="header">
    <div className="wrap nav">
    <a className="brand" href="#top" aria-label="NewsRank home">
    <span className="mark">N</span>
    <span>NewsRank<span className="period">.</span>
    </span>
    </a>
    <nav className={`nav-links${menuOpen ? " open" : ""}`} id="site-nav" aria-label="Main navigation">
    <a href="#features" aria-current={activeSection === "features" ? "location" : undefined} onClick={() => setMenuOpen(false)}>Features</a>
    <a href="#experience" aria-current={activeSection === "experience" ? "location" : undefined} onClick={() => setMenuOpen(false)}>Your experience</a>
    <a href="#how-it-works" aria-current={activeSection === "how-it-works" ? "location" : undefined} onClick={() => setMenuOpen(false)}>How it works</a>
    <a className="mobile-reader-link" href="/reader">Open Reader</a>
    </nav>
    <div className="nav-account">
      <a className="nav-reader" href="/reader">Open Reader <svg aria-hidden="true"><use href="#i-arrow"/></svg></a>
      <a className="button secondary nav-login" href="/login">Log in</a>
      <a className="button primary nav-signup" href="/signup">Sign up</a>
    </div>
    <button type="button" className="menu-toggle" ref={menuButton} aria-label={menuOpen ? "Close navigation" : "Open navigation"} aria-controls="site-nav" aria-expanded={menuOpen} onClick={() => setMenuOpen(open => !open)}>
    <svg aria-hidden="true">
    <use href={menuOpen ? "#i-x" : "#i-menu"} />
    </svg>
    </button>
    </div>
    </header>
  )
}

function Hero() {
  return (
    <section className="hero grain" id="top">
    <span className="hero-orbit left" aria-hidden="true">
    </span>
    <span className="hero-orbit right" aria-hidden="true">
    </span>
    <div className="wrap hero-inner">
    <div className="kicker">A more thoughtful news experience</div>
    <h1>Good reading<br />
    <em>starts here.</em>
    </h1>
    <p className="hero-copy">A quieter way to discover the news. Follow your interests, explore the headlines, and make room for the stories that matter to you.</p>
    <div className="hero-actions">
    <a className="button primary" href="/reader">Explore the Reader <svg aria-hidden="true">
    <use href="#i-arrow"/>
    </svg>
    </a>
    <a className="button secondary" href="#how-it-works">How it works <svg aria-hidden="true">
    <use href="#i-down"/>
    </svg>
    </a>
    </div>
    <p className="hero-foot">Less noise. More curiosity.</p>
    </div>
    <div className="hero-index">
    <a href="#features">Discover NewsRank <svg aria-hidden="true">
    <use href="#i-down"/>
    </svg>
    </a>
    </div>
    </section>
  )
}

function Features() {
  return (
    <section className="section section-rule" id="features">
    <div className="wrap">
    <div className="section-head center reveal">
    <span className="label">A reader built around you</span>
    <h2>Make room for<br />
    <em>what matters.</em>
    </h2>
    <p>All the essentials of a thoughtful reading experience, without the noise of an endless social feed.</p>
    </div>
    <div className="benefit-grid reveal">
    <article className="benefit personal">
    <div className="benefit-top">
    <div className="benefit-icon">
    <svg aria-hidden="true">
    <use href="#i-spark"/>
    </svg>
    </div>
    <span>01 / Personal</span>
    </div>
    <div className="art" aria-hidden="true">
    <svg viewBox="0 0 220 125">
    <ellipse className="faint" cx="110" cy="62" rx="82" ry="46" transform="rotate(-24 110 62)"/>
    <ellipse className="ink" cx="110" cy="62" rx="68" ry="35" transform="rotate(25 110 62)"/>
    <ellipse className="faint" cx="110" cy="62" rx="41" ry="51" transform="rotate(15 110 62)"/>
    <circle className="fill" cx="110" cy="62" r="22"/>
    <path className="ink" d="M110 48l3.5 10.5L124 62l-10.5 3.5L110 76l-3.5-10.5L96 62l10.5-3.5z"/>
    <circle className="solid" cx="174" cy="32" r="4"/>
    <circle className="dot" cx="50" cy="88" r="3"/>
    <circle className="dot" cx="106" cy="12" r="2"/>
    </svg>
    </div>
    <div>
    <h3>A feed of<br />your own.</h3>
    <p>Follow the subjects you care about and discover stories shaped by your interests.</p>
    </div>
    </article>
    <article className="benefit explore">
    <div className="benefit-top">
    <div className="benefit-icon">
    <svg aria-hidden="true">
    <use href="#i-globe"/>
    </svg>
    </div>
    <span>02 / Discovery</span>
    </div>
    <div className="art" aria-hidden="true">
    <svg viewBox="0 0 220 125">
    <circle className="warmfill" cx="110" cy="63" r="49"/>
    <ellipse className="accent" cx="110" cy="63" rx="22" ry="49" transform="rotate(-24 110 63)"/>
    <ellipse className="accent" cx="110" cy="63" rx="49" ry="19" transform="rotate(-24 110 63)"/>
    <path className="faint" d="M49 84c-15-5-20-12-15-18 13-17 63-30 110-29 24 0 42 4 45 12 4 9-9 20-29 28" strokeDasharray="3 5"/>
    <circle className="solid" cx="165" cy="75" r="4"/>
    <circle className="dot" cx="46" cy="84" r="3"/>
    <path className="accent" d="M178 19v12m-6-6h12M49 18v8m-4-4h8"/>
    </svg>
    </div>
    <div>
    <h3>See more of<br />the world.</h3>
    <p>Explore topics, countries and related coverage, with clear links to original publishers.</p>
    </div>
    </article>
    <article className="benefit library">
    <div className="benefit-top">
    <div className="benefit-icon">
    <svg aria-hidden="true">
    <use href="#i-save"/>
    </svg>
    </div>
    <span>03 / Your space</span>
    </div>
    <div className="art" aria-hidden="true">
    <svg viewBox="0 0 220 125">
    <rect className="fill" x="71" y="21" width="78" height="87" rx="6" transform="rotate(-12 110 64)"/>
    <rect className="warmfill" x="72" y="20" width="78" height="87" rx="6" transform="rotate(12 110 64)"/>
    <rect x="70" y="15" width="80" height="95" rx="6" fill="#f6f5eb" stroke="#446851"/>
    <path className="ink" d="M83 36h39M83 46h29M83 67h51M83 77h42M83 87h31"/>
    <path d="M126 15v30l-7-5-7 5V15" fill="#a9472c" stroke="#a9472c"/>
    <path className="faint" d="M49 70v14m-7-7h14M164 28v10m-5-5h10"/>
    <circle className="dot" cx="169" cy="93" r="3"/>
    </svg>
    </div>
    <div>
    <h3>Keep a little<br />library.</h3>
    <p>Save the stories worth revisiting and return to your own reading space whenever you like.</p>
    </div>
    </article>
    </div>
    </div>
    </section>
  )
}

const items = [{k:'01 / Curiosity',t:'A little more of what you love.',d:'From technology to culture, make space for your interests while staying open to something unexpected.',i:'spark'},{k:'02 / Perspective',t:'The world is bigger than one headline.',d:'Explore different topics and regions. Discover coverage from original publishers and decide what to read next.',i:'globe'},{k:'03 / Intention',t:'Good stories are worth keeping.',d:'Make time for the articles that stay with you. Save them in your own reading space and return when you are ready.',i:'save'}]
function Experience() {
  const [selected, setSelected] = useState(0)
  const [revision, setRevision] = useState(0)
  const item = items[selected]
  function choose(index: number, focus = false) {
    setSelected(index)
    setRevision(value => value + 1)
    if (focus) document.getElementById('tab-' + index)?.focus()
  }
  function handleTabKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let next: number
    switch (event.key) {
      case 'ArrowDown': case 'ArrowRight': next = (index + 1) % items.length; break
      case 'ArrowUp': case 'ArrowLeft': next = (index + items.length - 1) % items.length; break
      case 'Home': next = 0; break
      case 'End': next = items.length - 1; break
      default: return
    }
    event.preventDefault()
    choose(next, true)
  }
  return (
    <section className="experience grain" id="experience">
    <div className="wrap experience-layout">
    <div className="reveal">
    <div className="section-head">
    <span className="label">Your reading experience</span>
    <h2>News, on<br />
    <em>your terms.</em>
    </h2>
    <p>Reading should feel like a choice, not a chore. Take the time to find what interests you.</p>
    </div>
    <div className="tabs" role="tablist" aria-label="Reading benefits" aria-orientation="vertical">
    <button role="tab" id="tab-0" aria-selected={selected === 0} aria-controls="benefit-panel" tabIndex={selected === 0 ? 0 : -1} data-tab="0" onClick={() => choose(0)} onKeyDown={event => handleTabKey(event, 0)}>
    <span className="num">01.</span>
    <span>Follow your curiosity</span>
    <svg aria-hidden="true">
    <use href="#i-arrow"/>
    </svg>
    </button>
    <button role="tab" id="tab-1" aria-selected={selected === 1} aria-controls="benefit-panel" tabIndex={selected === 1 ? 0 : -1} data-tab="1" onClick={() => choose(1)} onKeyDown={event => handleTabKey(event, 1)}>
    <span className="num">02.</span>
    <span>Broaden your perspective</span>
    <svg aria-hidden="true">
    <use href="#i-arrow"/>
    </svg>
    </button>
    <button role="tab" id="tab-2" aria-selected={selected === 2} aria-controls="benefit-panel" tabIndex={selected === 2 ? 0 : -1} data-tab="2" onClick={() => choose(2)} onKeyDown={event => handleTabKey(event, 2)}>
    <span className="num">03.</span>
    <span>Return to what matters</span>
    <svg aria-hidden="true">
    <use href="#i-arrow"/>
    </svg>
    </button>
    </div>
    </div>
    <div className="editorial-panel reveal" role="tabpanel" id="benefit-panel" aria-labelledby={`tab-${selected}`} tabIndex={0}>
    <div className="panel-top">
    <span>THE NEWSRANK PHILOSOPHY</span>
    <span className="panel-mark">
    <svg aria-hidden="true">
    <use href={`#i-${item.i}`} id="panel-icon" />
    </svg>
    </span>
    </div>
    <div className={`panel-body${revision ? " enter" : ""}`} id="panel-body" key={revision}>
    <div className="panel-kicker" id="panel-kicker">{item.k}</div>
    <h3 id="panel-title">{item.t}</h3>
    <p id="panel-description">{item.d}</p>
    </div>
    <div className="panel-bottom">
    <span id="panel-index">{`0${selected + 1} — 03`}</span>
    <div className="dots" aria-hidden="true">{items.map((entry, index) =>
    <span key={entry.k} className={index === selected ? "on" : undefined} />)}</div>
    </div>
    </div>
    </div>
    </section>
  )
}
function HowItWorks() {
  return (
    <section className="section" id="how-it-works">
    <div className="wrap">
    <div className="section-head center reveal">
    <span className="label">How it works</span>
    <h2>Read. Discover. <em>Refine.</em>
    </h2>
    <p>Three simple steps to a more intentional news routine.</p>
    </div>
    <div className="how reveal">
    <article className="step">
    <div className="step-number">01</div>
    <h3>Discover headlines.</h3>
    <p>Explore the subjects and countries you care about, with clear publisher attribution.</p>
    </article>
    <article className="step">
    <div className="step-number">02</div>
    <h3>Shape your feed.</h3>
    <p>Follow interests and set preferences to make your reading experience more relevant to you.</p>
    </article>
    <article className="step">
    <div className="step-number">03</div>
    <h3>Make it your own.</h3>
    <p>Save worthwhile stories, refine your interests, and switch to headlines whenever you like.</p>
    </article>
    </div>
    </div>
    </section>
  )
}

function FinalCallToAction() {
  return (
    <section className="cta-section">
    <div className="wrap">
    <div className="cta grain reveal">
    <span className="label">Your news, your curiosity</span>
    <h2>Read with more<br />
    <em>intention.</em>
    </h2>
    <p>A focused news reader for discovering the stories that matter to you.</p>
    <a className="button" href="/reader">Open NewsRank <svg aria-hidden="true">
    <use href="#i-arrow"/>
    </svg>
    </a>
    <a className="subtle" href="#top">Back to top</a>
    </div>
    </div>
    </section>
  )
}

function Footer() {
  return (
    <footer className="footer">
    <div className="wrap">
    <div className="footer-top">
    <a href="#top" className="brand" aria-label="NewsRank home">
    <span className="mark">N</span>
    <span>NewsRank<span className="period">.</span>
    </span>
    </a>
    <nav className="footer-links" aria-label="Footer navigation">
    <a href="#features">Features</a>
    <a href="#experience">Your experience</a>
    <a href="#how-it-works">How it works</a>
    <a href="/reader">Open Reader</a>
    </nav>
    </div>
    <div className="footer-bottom">
    <span>NewsRank &middot; A more thoughtful news experience</span>
    <span>Personalized news reader</span>
    </div>
    </div>
    </footer>
  )
}


export default function LandingPage() {
  const root = useRef<HTMLDivElement>(null)
  const [activeSection, setActiveSection] = useState('')
  useEffect(() => {
    const page = root.current
    if (!page || !('IntersectionObserver' in window)) return
    const sections = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (entry.isIntersecting) setActiveSection(entry.target.id)
      })
    }, { rootMargin: '-25% 0px -45% 0px' })
    page.querySelectorAll('main section[id]:not(#top)').forEach(section => sections.observe(section))
    const top = page.querySelector('#top')
    const topObserver = new IntersectionObserver(entries => {
      if (entries[0]?.isIntersecting) setActiveSection('')
    }, { rootMargin: '-15% 0px -45% 0px' })
    if (top) topObserver.observe(top)
    let reveal: IntersectionObserver | undefined
    if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      page.classList.add('js')
      reveal = new IntersectionObserver(entries => {
        entries.forEach(entry => {
          if (entry.isIntersecting) {
            entry.target.classList.add('seen')
            reveal?.unobserve(entry.target)
          }
        })
      }, { threshold: .06 })
      page.querySelectorAll('.reveal').forEach(element => reveal?.observe(element))
    }
    return () => {
      sections.disconnect()
      topObserver.disconnect()
      reveal?.disconnect()
      page.classList.remove('js')
    }
  }, [])
  return <div ref={root}>
    <LandingIcons />
    <a className="skip" href="#main">Skip to content</a>
    <Header activeSection={activeSection} />
    <main id="main">
      <Hero />
      <Features />
      <Experience />
      <HowItWorks />
      <FinalCallToAction />
    </main>
    <Footer />
  </div>
}
