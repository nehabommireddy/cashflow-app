import { DatasetPicker } from "./_components/DatasetPicker";
import { Hero } from "./_components/Hero";
import { UploadFlow } from "./_components/UploadFlow";

export default function StartPage() {
  return (
    <main className="flex-1 bg-page text-ink">
      <Hero />

      <section id="datasets" className="mx-auto max-w-[1264px] scroll-mt-8 px-14 pt-24 pb-20">
        <div className="max-w-[880px]">
          <p className="text-sm font-medium text-muted">Sample data</p>
          <h2 className="headline mt-3 text-[44px] text-balance">
            <span className="text-lead">Start with a sample company.</span>{" "}
            <span className="text-rest">Pick one and the forecast opens with its data.</span>
          </h2>
        </div>
        <DatasetPicker />
      </section>

      <section id="upload" className="scroll-mt-8 px-3 pb-3">
        <div className="rounded-hero bg-panel px-5">
          <div className="mx-auto max-w-[1200px] px-6 py-20">
            <div className="max-w-[880px]">
              <p className="text-sm font-medium text-muted">Your own data</p>
              <h2 className="headline mt-3 text-[44px] text-balance">
                <span className="text-lead">Upload your own files.</span>{" "}
                <span className="text-rest">
                  Check them, mark which accounts are operating cash, then forecast.
                </span>
              </h2>
            </div>
            <UploadFlow />
          </div>
        </div>
      </section>

      <footer className="mx-auto flex max-w-[1264px] items-center justify-between gap-8 px-14 py-8 text-sm text-muted">
        <span className="font-display text-ink">Runway</span>
        <span>Customer funds are shown for reference and never counted as operating cash.</span>
      </footer>
    </main>
  );
}
