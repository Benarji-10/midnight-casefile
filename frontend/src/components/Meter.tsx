import { cx } from "../lib/format";

interface MeterProps {
  label: string;
  value: number;
  tone: "stress" | "trust";
}

export function Meter({ label, value, tone }: MeterProps) {
  const v = Math.max(0, Math.min(100, value));
  return (
    <span className={cx("meter", `meter-${tone}`, tone === "stress" && v >= 70 && "meter-hot")} title={`${label} ${Math.round(v)} / 100`}>
      <span className="meter-label">{label}</span>
      <span className="meter-track">
        <span className="meter-fill" style={{ width: `${v}%` }} />
      </span>
      <span className="meter-value">{Math.round(v)}</span>
    </span>
  );
}
