import { CheckCircle2, Construction } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { PageHeader } from "@/components/shell/AppShell";
import { Card } from "@/components/ui/Card";
import { PhaseBadge } from "@/components/ui/Pill";
import { t } from "@/i18n";
import { MODULES, moduleBySlug } from "@/lib/modules";

export function generateStaticParams() {
  return MODULES.filter((m) => !m.available && m.slug).map((m) => ({ module: m.slug }));
}

export async function generateMetadata({ params }: PageProps<"/[module]">): Promise<Metadata> {
  const { module } = await params;
  const m = moduleBySlug(module);
  return { title: m ? t(m.label) : "Nicht gefunden" };
}

/** Platzhalter für Module späterer Phasen: eindeutig als noch nicht umgesetzt gekennzeichnet. */
export default async function ModulePage({ params }: PageProps<"/[module]">) {
  const { module } = await params;
  const m = moduleBySlug(module);
  if (!m || m.available) notFound();
  const Icon = m.icon;
  return (
    <>
      <PageHeader
        title={t(m.label)}
        description={m.summary}
        actions={<PhaseBadge phase={m.phase} />}
      />
      <div className="grid gap-4 px-4 pb-8 sm:px-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title="Nicht umgesetzt" icon={Construction}>
          <div className="flex items-start gap-4">
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent-text">
              <Icon className="h-5 w-5" aria-hidden />
            </span>
            <div className="text-sm text-fg-muted">
              <p>
                Dieses Modul ist in der aktuellen Ausbaustufe bewusst{" "}
                <strong className="text-fg">nicht umgesetzt</strong> (siehe IMPLEMENTATION_PLAN.md).
                Es werden hier keine Platzhalterdaten angezeigt. Die Plattform löst derzeit keine
                kostenpflichtigen Anbieterabfragen aus.
              </p>
              <p className="mt-3 font-medium text-fg">Möglicher Funktionsumfang</p>
              <ul className="mt-2 flex flex-col gap-1.5">
                {m.planned.map((item) => (
                  <li key={item} className="flex gap-2">
                    <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-fg-subtle" aria-hidden />
                    {item}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </Card>
        <Card title="Bereits verfügbar">
          <ul className="flex flex-col gap-1 text-sm">
            {MODULES.filter((x) => x.available).map((x) => (
              <li key={x.href}>
                <Link
                  href={x.href}
                  className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-fg-muted hover:bg-surface-2 hover:text-fg"
                >
                  <x.icon className="h-4 w-4 text-fg-subtle" aria-hidden />
                  {t(x.label)}
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  );
}
