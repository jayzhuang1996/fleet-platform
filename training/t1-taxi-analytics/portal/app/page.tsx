import { supabase } from '@/lib/supabase'
import RevenueChart from './components/RevenueChart'

async function getRevenueData() {
  const { data, error } = await supabase
    .from('zone_revenue')
    .select('pickup_zone, trip_count, total_revenue, avg_fare')
    .order('total_revenue', { ascending: false })
    .limit(15)

  if (error) throw new Error(error.message)
  return data ?? []
}

export default async function Page() {
  const rows = await getRevenueData()

  const totalRevenue = rows.reduce((s, r) => s + Number(r.total_revenue), 0)
  const totalTrips   = rows.reduce((s, r) => s + Number(r.trip_count), 0)
  const topZone      = rows[0]?.pickup_zone ?? '—'

  return (
    <main className="min-h-screen bg-[#0d1117] text-[#e6edf3] p-8">
      <div className="max-w-4xl mx-auto">

        <div className="mb-8">
          <p className="text-xs font-mono tracking-widest text-[#3ecf8e] uppercase mb-2">
            NYC Taxi Analytics · Jan 2024
          </p>
          <h1 className="text-3xl font-bold mb-1">Zone Revenue Dashboard</h1>
          <p className="text-[#8b949e] text-sm">
            Top 15 pickup zones by total revenue · powered by dbt + Supabase
          </p>
        </div>

        <div className="grid grid-cols-3 gap-4 mb-8">
          {[
            { label: 'Total Revenue', value: `$${(totalRevenue / 1_000_000).toFixed(2)}M` },
            { label: 'Total Trips',   value: totalTrips.toLocaleString() },
            { label: 'Top Zone',      value: topZone },
          ].map(({ label, value }) => (
            <div key={label} className="bg-[#161b22] border border-[#30363d] rounded-xl p-5">
              <p className="text-xs text-[#8b949e] uppercase tracking-wider mb-1">{label}</p>
              <p className="text-xl font-semibold">{value}</p>
            </div>
          ))}
        </div>

        <div className="bg-[#161b22] border border-[#30363d] rounded-xl p-6 mb-8">
          <h2 className="text-sm font-semibold text-[#8b949e] uppercase tracking-wider mb-4">
            Revenue by Pickup Zone
          </h2>
          <RevenueChart data={rows.map(r => ({
            pickup_zone:   r.pickup_zone,
            trip_count:    Number(r.trip_count),
            total_revenue: Number(r.total_revenue),
            avg_fare:      Number(r.avg_fare),
          }))} />
        </div>

        <div className="bg-[#161b22] border border-[#30363d] rounded-xl overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-[#30363d]">
                {['Zone', 'Trips', 'Revenue', 'Avg Fare'].map(h => (
                  <th key={h} className="text-left px-5 py-3 text-xs text-[#8b949e] uppercase tracking-wider font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={r.pickup_zone} className={i % 2 === 0 ? 'bg-[#0d1117]/40' : ''}>
                  <td className="px-5 py-3 font-medium">{r.pickup_zone}</td>
                  <td className="px-5 py-3 text-[#8b949e]">{Number(r.trip_count).toLocaleString()}</td>
                  <td className="px-5 py-3 text-[#3ecf8e]">${Number(r.total_revenue).toLocaleString('en-US', { maximumFractionDigits: 0 })}</td>
                  <td className="px-5 py-3 text-[#8b949e]">${Number(r.avg_fare).toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

      </div>
    </main>
  )
}
