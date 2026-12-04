import { AppShell } from "@/components/shell/AppShell";

export default function PlatformLayout({ children }: LayoutProps<"/">) {
  return <AppShell>{children}</AppShell>;
}
