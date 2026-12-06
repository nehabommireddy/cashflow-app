import { ForecastProvider } from "@/lib/store";
import { Dashboard } from "./_components/Dashboard";

export default function DashboardPage() {
  return (
    <ForecastProvider>
      <Dashboard />
    </ForecastProvider>
  );
}
