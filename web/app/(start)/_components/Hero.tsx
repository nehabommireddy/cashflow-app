import Link from "next/link";
import { ArrowIcon } from "./icons";

const navLink =
  "rounded-full px-3 py-1.5 text-sm text-white/80 transition-colors duration-150 hover:bg-white/10 hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white";

const heroButton =
  "inline-flex h-11 items-center justify-center gap-2 rounded-btn px-5 text-sm font-medium transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white";

export function Hero() {
  return (
    <div className="p-3">
      <div className="hero-gradient relative overflow-hidden rounded-hero">
        <header className="px-5 pt-5">
          <nav
            aria-label="Main"
            className="mx-auto flex h-14 max-w-[1200px] items-center justify-between rounded-2xl border border-white/15 bg-white/[0.07] pr-3 pl-6 backdrop-blur-md"
          >
            <Link
              href="/"
              className="font-display text-lg font-medium tracking-tight text-white focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-white"
            >
              Runway
            </Link>
            <div className="flex items-center gap-1">
              <a href="#datasets" className={navLink}>
                Sample data
              </a>
              <a href="#upload" className={navLink}>
                Upload
              </a>
              <Link href="/dashboard" className={navLink}>
                Dashboard
              </Link>
            </div>
          </nav>
        </header>

        <div className="mx-auto grid max-w-[1200px] grid-cols-[minmax(0,1fr)_360px] items-end gap-10 px-6 pt-28 pb-24 xl:grid-cols-[minmax(0,1fr)_400px] xl:gap-16">
          <div>
            <p className="inline-flex items-center gap-2 rounded-full border border-white/20 px-3 py-1 text-sm text-white/80">
              <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-mint" />
              Cash flow forecast for early-stage fintech teams
            </p>
            <h1 className="headline text-mint-gradient mt-7 pb-2 text-[56px] xl:text-[72px]">
              Know how long your operating cash will last.
            </h1>
            <p className="mt-6 max-w-[560px] text-lg leading-relaxed text-white/75">
              Runway answers two questions: do you have enough operating cash, and how many months
              until it runs out. Money you hold for customers is kept apart and never counts as
              operating cash.
            </p>
            <div className="mt-10 flex items-center gap-3">
              <a href="#datasets" className={`${heroButton} bg-white text-ink hover:bg-white/90`}>
                Try sample data
                <ArrowIcon />
              </a>
              <a
                href="#upload"
                className={`${heroButton} border border-white/30 text-white hover:bg-white/10`}
              >
                Upload your files
              </a>
            </div>
          </div>

          <div className="rounded-hero border border-white/15 bg-white/[0.06] p-6 backdrop-blur-md">
            <p className="text-sm text-white/60">What counts toward runway</p>
            <ul className="mt-4 space-y-3">
              <li className="flex items-center justify-between gap-4 rounded-card bg-white/[0.08] px-4 py-3.5">
                <span>
                  <span className="block font-display text-white">Operating accounts</span>
                  <span className="block text-sm text-white/60">Cash the company can spend</span>
                </span>
                <span className="shrink-0 rounded-full bg-mint px-3 py-1 text-sm font-medium text-navy-900">
                  Counted
                </span>
              </li>
              <li className="flex items-center justify-between gap-4 rounded-card bg-white/[0.08] px-4 py-3.5">
                <span>
                  <span className="block font-display text-white">Customer funds</span>
                  <span className="block text-sm text-white/60">Held on behalf of customers</span>
                </span>
                <span className="shrink-0 rounded-full border border-white/30 px-3 py-1 text-sm whitespace-nowrap font-medium text-white">
                  Never counted
                </span>
              </li>
            </ul>
            <p className="mt-4 text-sm leading-relaxed text-white/60">
              You decide which is which when you upload. The sample companies come already tagged.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
