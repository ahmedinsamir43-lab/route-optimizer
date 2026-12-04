"use client";

import { BarChart3, FileDown, Gauge, Timer } from "lucide-react";
import { useMemo, useState } from "react";

import { GroupedBars, InlineBar, LineChart } from "@/components/charts/Charts";
import { PageHeader } from "@/components/shell/AppShell";
import { Card } from "@/components/ui/Card";
import { Button, DataTable, Input } from "@/components/ui/Form";
import { SimulatedBadge } from "@/components/ui/Pill";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { downloadCsv } from "@/lib/tms/export";
import { fmt } from "@/lib/tms/format";
import { useResource } from "@/lib/tms/hooks";
import { dayLabel } from "@/lib/tms/labels";
import type { Analytics, GroupStats, SettingsData } from "@/lib/tms/types";

type Dim = "by_depot" | "by_driver" | "by_vehicle_type" | "by_customer";
type Metric = "cost" | "revenue" | "margin" | "km" | "otd" | "cost_per_km" | "utilization";

const DIMS: { value: Dim; label: string }[] = [
  { value: "by_depot", label: "Depot" },
  { value: "by_driver", label: "Fahrer" },
  { value: "by_vehicle_type", label: "Fahrzeugtyp" },
  { value: "by_customer", label: "Kunde" },
];

const METRICS: { value: Metric; label: string; show: (v: number) => string }[] = [
  { value: "margin", label: "Deckungsbeitrag", show: fmt.eur },
  { value: "revenue", label: "Erlös", show: fmt.eur },
  { value: "cost", label: "Kosten", show: fmt.eur },
  { value: "km", label: "Kilometer", show: fmt.km },
  { value: "otd", label: "Termintreue", show: fmt.pct },
  { value: "cost_per_km", label: "€/km", show: (v) => `${fmt.two(v)} €` },
  { value: "utilization", label: "Auslastung", show: fmt.pct },
];

const dd = (iso: string) => `${iso.slice(8, 10)}.${iso.slice(5, 7)}.`;

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-2xl border border-line bg-surface px-4 py-3 shadow-card">
      <p className="text-[11px] text-fg-subtle">{label}</p>
      <p className="mt-0.5 text-xl font-semibold tracking-tight text-fg tabular-nums">{value}</p>
      {sub && <p className="text-[11px] text-fg-subtle">{sub}</p>}
    </div>
  );
}

/** Analytics: Zeitreihen, Vergleiche je Dimension mit Drill-down, verspätete Zustellungen. */
export function AnalyticsModule() {
  const [period, setPeriod] = useState<"week" | "month" | "custom">("month");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [dim, setDim] = useState<Dim>("by_depot");
  const [metric, setMetric] = useState<Metric>("margin");
  const [showTable, setShowTable] = useState(false);
  const query =
    period === "custom"
      ? from && to
        ? `analytics?period=custom&from=${from}&to=${to}`
        : null
      : `analytics?period=${period}`;
  const res = useResource<Analytics>(query);
  const settings = useResource<SettingsData>("settings");
  const a = res.data;

  const totals = useMemo(() => {
    if (!a) return null;
    const actual = a.series;
    const sum = (k: "tours" | "deliveries" | "cost" | "revenue" | "km" | "saved_km") =>
      actual.reduce((s, d) => s + (d[k] ?? 0), 0);
    const otdDays = actual.filter((d) => d.otd != null && d.deliveries > 0);
    const otd = otdDays.length
      ? otdDays.reduce((s, d) => s + (d.otd ?? 0) * d.deliveries, 0) /
        otdDays.reduce((s, d) => s + d.deliveries, 0)
      : null;
    return {
      tours: sum("tours"),
      deliveries: sum("deliveries"),
      cost: sum("cost"),
      revenue: sum("revenue"),
      km: sum("km"),
      saved: sum("saved_km"),
      otd,
      forecast: actual.some((d) => d.forecast),
    };
  }, [a]);

  const rows: GroupStats[] = a ? a[dim] : [];
  const m = METRICS.find((x) => x.value === metric)!;
  const metricVal = (r: GroupStats) => (r[metric] as number | null) ?? 0;
  const sorted = [...rows].sort((x, y) => metricVal(y) - metricVal(x));
  const maxVal = Math.max(0, ...sorted.map(metricVal));
  const labels = a?.series.map((d) => dd(d.date)) ?? [];
  const target = settings.data?.settings.otd_target_percent;

  const exportCsv = () => {
    if (!a) return;
    downloadCsv(`analytics-${a.from}-${a.to}.csv`, [
      [
        "Datum",
        "Touren",
        "Zustellungen",
        "OTD %",
        "Kosten EUR",
        "Erlös EUR",
        "km",
        "EUR/km",
        "Auslastung %",
        "eingesparte km",
        "Prognose",
      ],
      ...a.series.map((d) => [
        d.date,
        d.tours,
        d.deliveries,
        d.otd,
        d.cost,
        d.revenue,
        d.km,
        d.cost_per_km,
        d.utilization,
        d.saved_km,
        d.forecast ? "ja" : "nein",
      ]),
      [],
      [
        DIMS.find((x) => x.value === dim)!.label,
        "Touren",
        "Zustellungen",
        "OTD %",
        "km",
        "Kosten",
        "Erlös",
        "DB",
        "DB %",
        "EUR/km",
        "Auslastung %",
        "Ø Verspätung min",
      ],
      ...sorted.map((r) => [
        r.label,
        r.tours,
        r.deliveries,
        r.otd,
        r.km,
        r.cost,
        r.revenue,
        r.margin,
        r.margin_percent,
        r.cost_per_km,
        r.utilization,
        r.avg_delay,
      ]),
    ]);
  };

  return (
    <>
      <PageHeader
        title="Analytics & Statistik"
        description="Leistungs- und Wirtschaftlichkeitskennzahlen je Zeitraum, Depot, Fahrer, Fahrzeugtyp und Kunde"
        actions={
          <>
            <Segmented
              label="Zeitraum"
              value={period}
              onChange={setPeriod}
              options={[
                { value: "week", label: "Woche" },
                { value: "month", label: "Monat" },
                { value: "custom", label: "Frei" },
              ]}
            />
            {period === "custom" && (
              <>
                <Input
                  type="date"
                  aria-label="Von"
                  value={from}
                  onChange={(e) => setFrom(e.target.value)}
                  className="w-40"
                />
                <Input
                  type="date"
                  aria-label="Bis"
                  value={to}
                  min={from}
                  onChange={(e) => setTo(e.target.value)}
                  className="w-40"
                />
              </>
            )}
            <Button icon={FileDown} disabled={!a} onClick={exportCsv}>
              CSV
            </Button>
          </>
        }
      />
      <div className="flex flex-col gap-4 px-4 pb-8 sm:px-6">
        {res.error ? (
          <Card>
            <ErrorState message={res.error} onRetry={res.reload} />
          </Card>
        ) : !query ? (
          <Card>
            <EmptyState
              title="Zeitraum wählen"
              hint="Von- und Bis-Datum angeben (höchstens 120 Tage)."
            />
          </Card>
        ) : !a || !totals ? (
          <div className="grid gap-3 sm:grid-cols-4">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-20" />
            ))}
            <Skeleton className="h-64 sm:col-span-4" />
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2 text-xs text-fg-subtle">
              {dayLabel(a.from)} – {dayLabel(a.to)}
              {a.meta.simulated && <SimulatedBadge />}
              {totals.forecast && <span>· enthält den laufenden Tag als Prognose</span>}
            </div>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-8">
              <Tile label="Touren" value={fmt.int(totals.tours)} />
              <Tile label="Zustellungen" value={fmt.int(totals.deliveries)} />
              <Tile
                label="Termintreue (OTD)"
                value={totals.otd == null ? "–" : fmt.pct(totals.otd)}
                sub={target ? `Ziel ${fmt.pct(target)}` : undefined}
              />
              <Tile
                label="Kilometer"
                value={fmt.int(totals.km)}
                sub={`${fmt.int(totals.saved)} km eingespart`}
              />
              <Tile label="Kosten" value={fmt.eur(totals.cost)} />
              <Tile label="Erlös" value={fmt.eur(totals.revenue)} />
              <Tile
                label="Deckungsbeitrag"
                value={fmt.eur(totals.revenue - totals.cost)}
                sub={
                  totals.revenue
                    ? fmt.pct(((totals.revenue - totals.cost) / totals.revenue) * 100)
                    : undefined
                }
              />
              <Tile
                label="Kosten je km"
                value={totals.km ? `${fmt.two(totals.cost / totals.km)} €` : "–"}
              />
            </div>

            <div className="grid gap-4 xl:grid-cols-2">
              <Card
                title="Kosten und Erlös je Tag"
                icon={BarChart3}
                actions={
                  <Button size="sm" variant="ghost" onClick={() => setShowTable((v) => !v)}>
                    {showTable ? "Diagramm" : "Tabelle"}
                  </Button>
                }
              >
                {a.series.length === 0 ? (
                  <EmptyState title="Keine Daten im Zeitraum" />
                ) : showTable ? (
                  <div className="max-h-56 overflow-y-auto text-xs">
                    <table className="w-full tabular-nums">
                      <thead>
                        <tr className="text-fg-subtle">
                          <th className="text-left font-medium">Tag</th>
                          <th className="text-right font-medium">Kosten</th>
                          <th className="text-right font-medium">Erlös</th>
                          <th className="text-right font-medium">OTD</th>
                        </tr>
                      </thead>
                      <tbody>
                        {a.series.map((d) => (
                          <tr key={d.date} className="border-t border-line/60 text-fg-muted">
                            <td>
                              {dd(d.date)}
                              {d.forecast ? " (Prognose)" : ""}
                            </td>
                            <td className="text-right">{fmt.eur(d.cost)}</td>
                            <td className="text-right">{fmt.eur(d.revenue)}</td>
                            <td className="text-right">{d.otd == null ? "–" : fmt.pct(d.otd)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <GroupedBars
                    ariaLabel="Kosten und Erlös je Tag"
                    labels={labels}
                    format={fmt.eur}
                    axisFormat={(v) => (v >= 1000 ? `${fmt.int(v / 1000)} T€` : fmt.eur(v))}
                    muted={a.series.map((d) => d.forecast)}
                    series={[
                      {
                        key: "cost",
                        label: "Kosten",
                        color: "var(--series-1)",
                        values: a.series.map((d) => d.cost),
                      },
                      {
                        key: "revenue",
                        label: "Erlös",
                        color: "var(--series-2)",
                        values: a.series.map((d) => d.revenue),
                      },
                    ]}
                    extraLegend={
                      totals.forecast ? <span>blass = Prognose (laufender Tag)</span> : null
                    }
                  />
                )}
              </Card>
              <Card
                title="Termintreue je Tag"
                icon={Timer}
                subtitle="Anteil Zustellungen im Zeitfenster"
              >
                {a.series.length === 0 ? (
                  <EmptyState title="Keine Daten im Zeitraum" />
                ) : (
                  <LineChart
                    ariaLabel="Termintreue je Tag in Prozent"
                    labels={labels}
                    format={(v) => `${fmt.int(v)} %`}
                    min={Math.max(
                      0,
                      Math.floor(
                        Math.min(target ?? 100, ...a.series.map((d) => d.otd ?? 100)) / 10,
                      ) *
                        10 -
                        10,
                    )}
                    maxValue={100}
                    target={
                      target ? { value: target, label: `Ziel ${fmt.int(target)} %` } : undefined
                    }
                    series={{
                      key: "otd",
                      label: "Termintreue",
                      color: "var(--series-1)",
                      values: a.series.map((d) => d.otd),
                    }}
                  />
                )}
              </Card>
            </div>

            <Card
              title="Vergleich"
              icon={Gauge}
              subtitle={dim === "by_customer" ? a.cost_allocation : "Zeile wählen für Details"}
              actions={
                <>
                  <Segmented
                    label="Dimension"
                    value={dim}
                    onChange={setDim}
                    options={DIMS}
                    size="xs"
                  />
                  <select
                    aria-label="Kennzahl für Balken"
                    value={metric}
                    onChange={(e) => setMetric(e.target.value as Metric)}
                    className="rounded-lg border border-line-strong bg-surface px-2 py-1 text-xs text-fg"
                  >
                    {METRICS.map((x) => (
                      <option key={x.value} value={x.value}>
                        {x.label}
                      </option>
                    ))}
                  </select>
                </>
              }
              bodyClassName="p-0"
            >
              <DataTable
                rows={sorted}
                rowKey={(r) => r.key}
                empty={<EmptyState title="Keine Daten" />}
                columns={[
                  {
                    key: "label",
                    label: DIMS.find((x) => x.value === dim)!.label,
                    render: (r) => <span className="font-medium text-fg">{r.label}</span>,
                  },
                  {
                    key: "bar",
                    label: m.label,
                    render: (r) => (
                      <InlineBar
                        value={metricVal(r)}
                        max={maxVal}
                        label={r[metric] == null ? "–" : m.show(metricVal(r))}
                      />
                    ),
                  },
                  ...(dim === "by_customer"
                    ? []
                    : [
                        {
                          key: "tours",
                          label: "Touren",
                          align: "right" as const,
                          render: (r: GroupStats) => r.tours,
                        },
                      ]),
                  { key: "del", label: "Zustell.", align: "right", render: (r) => r.deliveries },
                  {
                    key: "otd",
                    label: "OTD",
                    align: "right",
                    render: (r) => (r.otd == null ? "–" : fmt.pct(r.otd)),
                  },
                  { key: "km", label: "km", align: "right", render: (r) => fmt.int(r.km) },
                  { key: "cost", label: "Kosten", align: "right", render: (r) => fmt.eur(r.cost) },
                  { key: "rev", label: "Erlös", align: "right", render: (r) => fmt.eur(r.revenue) },
                  {
                    key: "db",
                    label: "DB %",
                    align: "right",
                    render: (r) => (r.margin_percent == null ? "–" : fmt.pct(r.margin_percent)),
                  },
                  {
                    key: "delay",
                    label: "Ø Verspätung",
                    align: "right",
                    render: (r) => (r.avg_delay == null ? "–" : `${fmt.one(r.avg_delay)} min`),
                  },
                ]}
              />
            </Card>

            <Card
              title="Verspätete Zustellungen"
              subtitle="Größte Verspätungen im Zeitraum (höchstens 50)"
              bodyClassName="p-0"
            >
              <DataTable
                rows={a.late_deliveries}
                rowKey={(r) => `${r.order}-${r.tour}`}
                empty={<EmptyState title="Keine verspäteten Zustellungen" />}
                columns={[
                  { key: "date", label: "Tag", render: (r) => dd(r.date) },
                  {
                    key: "order",
                    label: "Auftrag",
                    render: (r) => <span className="font-medium text-fg">{r.order}</span>,
                  },
                  { key: "cust", label: "Kunde", render: (r) => r.customer },
                  { key: "city", label: "Ort", render: (r) => r.city },
                  { key: "tour", label: "Tour", render: (r) => r.tour },
                  {
                    key: "delay",
                    label: "Verspätung",
                    align: "right",
                    render: (r) => `${Math.round(r.delay_minutes)} min`,
                  },
                ]}
              />
            </Card>
            <p className="text-[11px] text-fg-subtle">
              Kosten aus Kostensätzen (Kraftstoff, Personal, Maut, Fahrzeug) und geschätzten
              Strecken (Luftlinie × Umwegfaktor). Vergangene Tage im Demobetrieb sind simuliert.
              Termintreue: Anteil der Zustellungen bis Zeitfensterende.
            </p>
          </>
        )}
      </div>
    </>
  );
}
