import { useEffect, useRef, useState } from "react";
import { cx, formatPercent, trustTone } from "../../utils/helpers";

const TONE_STROKE = {
  good: "#059669",
  warn: "#d97706",
  bad: "#dc2626",
};

function toneFor(value) {
  const score = Number(value) || 0;
  if (score >= 90) return TONE_STROKE.good;
  if (score >= 75) return TONE_STROKE.warn;
  return TONE_STROKE.bad;
}

/**
 * Semi-circular gauge for the Data Trust Score.
 *
 * `compareTo` renders a faint arc behind the main one so the dashboard can show
 * the before/after jump produced by Auto-Heal.
 */
export default function TrustGauge({
  score = 0,
  compareTo = null,
  label = "Data Trust Score",
  sub,
  sweepTo = null,
  sweepDuration = 12000,
}) {
  const value = Math.max(0, Math.min(100, Number(score) || 0));
  const compare = compareTo === null ? null : Math.max(0, Math.min(100, Number(compareTo) || 0));
  const target =
    sweepTo === null || sweepTo === undefined
      ? value
      : Math.max(0, Math.min(100, Number(sweepTo) || 0));
  const [display, setDisplay] = useState(target);
  const displayRef = useRef(target);

  useEffect(() => {
    const from = displayRef.current;
    const to = target;
    if (Math.abs(to - from) < 0.01) return undefined;

    const duration =
      sweepTo === null || sweepTo === undefined ? 700 : Math.max(Number(sweepDuration) || 0, 0);
    if (duration === 0) {
      displayRef.current = to;
      setDisplay(to);
      return undefined;
    }

    const started = performance.now();
    let frame;
    const step = (now) => {
      const progress = Math.min((now - started) / duration, 1);
      const eased = 1 - Math.pow(1 - progress, 3);
      const next = from + (to - from) * eased;
      displayRef.current = next;
      setDisplay(next);
      if (progress < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [target, sweepTo, sweepDuration]);

  const radius = 70;
  const circumference = Math.PI * radius;
  const dash = (display / 100) * circumference;
  const compareDash = compare === null ? 0 : (compare / 100) * circumference;

  return (
    <div className="flex flex-col items-center">
      <svg viewBox="0 0 180 110" className="w-full max-w-[240px]">
        <path
          d={`M 20 95 A ${radius} ${radius} 0 0 1 160 95`}
          fill="none"
          stroke="currentColor"
          className="text-neutral-200 dark:text-neutral-800"
          strokeWidth="12"
          strokeLinecap="butt"
        />
        {compare !== null && (
          <path
            d={`M 20 95 A ${radius} ${radius} 0 0 1 160 95`}
            fill="none"
            stroke={toneFor(compare)}
            strokeOpacity="0.3"
            strokeWidth="12"
            strokeDasharray={`${compareDash} ${circumference}`}
          />
        )}
        <path
          d={`M 20 95 A ${radius} ${radius} 0 0 1 160 95`}
          fill="none"
          stroke={toneFor(display)}
          strokeWidth="12"
          strokeDasharray={`${dash} ${circumference}`}
        />
        <text
          x="90"
          y="80"
          textAnchor="middle"
          className={cx("fill-current font-mono text-2xl font-bold", trustTone(display))}
          style={{ fontSize: "26px" }}
        >
          {formatPercent(display, 1)}
        </text>
      </svg>
      <p className="mt-2 text-sm font-semibold text-neutral-800 dark:text-neutral-200">{label}</p>
      {sub && <p className="text-sm text-neutral-600 dark:text-neutral-400">{sub}</p>}
    </div>
  );
}
