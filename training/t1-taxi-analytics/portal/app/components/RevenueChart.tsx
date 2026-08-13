'use client'

import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid,
  Tooltip, ResponsiveContainer,
} from 'recharts'

interface Row {
  pickup_zone: string
  trip_count: number
  total_revenue: number
  avg_fare: number
}

interface Props { data: Row[] }

const fmt = (v: number) =>
  v >= 1000 ? `$${(v / 1000).toFixed(0)}k` : `$${v.toFixed(0)}`

export default function RevenueChart({ data }: Props) {
  return (
    <ResponsiveContainer width="100%" height={380}>
      <BarChart data={data} margin={{ top: 8, right: 16, left: 8, bottom: 80 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#2d3748" />
        <XAxis
          dataKey="pickup_zone"
          tick={{ fill: '#9ca3af', fontSize: 11 }}
          angle={-40}
          textAnchor="end"
          interval={0}
        />
        <YAxis
          tickFormatter={fmt}
          tick={{ fill: '#9ca3af', fontSize: 11 }}
        />
        <Tooltip
          formatter={(v) => [`$${Number(v).toLocaleString('en-US', { maximumFractionDigits: 0 })}`, 'Revenue']}
          contentStyle={{ background: '#1a1d27', border: '1px solid #2d3748', borderRadius: 8 }}
          labelStyle={{ color: '#e2e8f0' }}
        />
        <Bar dataKey="total_revenue" fill="#3ecf8e" radius={[4, 4, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  )
}
