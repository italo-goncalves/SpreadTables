import { useEffect, useRef, useState } from "react";
import { clampNumber, NumberLimits, parseNumber, withinLimits } from "../numbers";

interface Props extends NumberLimits {
  value: number;
  onChange: (v: number) => void;
  /** Shown inside the field, after the number: "%", "rows", "m". */
  unit?: string;
  /** How much ArrowUp / ArrowDown change the value (Shift: ten times as much). */
  step?: number;
  title?: string;
  className?: string;
  "aria-label"?: string;
}

/**
 * A number field that can be cleared and retyped: the text is the person's until it leaves the
 * field, and only values already inside the limits are passed on while typing. On blur the value
 * is brought inside the limits, or put back if the text is not a number. "2,5" works like "2.5".
 */
export function NumberField({ value, onChange, unit, step, title, className, min, max, integer, ...rest }: Props) {
  const limits = { min, max, integer };
  const [text, setText] = useState(String(value));
  const focused = useRef(false);
  // a value changed from outside (another control, undo) replaces the text unless the person is typing
  useEffect(() => {
    if (!focused.current) setText(String(value));
  }, [value]);
  const parsed = parseNumber(text);
  const bad = parsed === null || !withinLimits(parsed, limits);
  const hint = [min !== undefined && `at least ${min}`, max !== undefined && `at most ${max}`, integer && "a whole number"].filter(Boolean).join(", ");
  const commit = () => {
    const v = parsed === null ? value : clampNumber(parsed, limits);
    setText(String(v));
    if (v !== value) onChange(v);
  };
  const input = (
    <input
      className={`input num${className ? ` ${className}` : ""}`}
      type="text"
      inputMode="decimal"
      value={text}
      title={title ?? (hint ? `A number, ${hint}` : undefined)}
      aria-label={rest["aria-label"]}
      aria-invalid={bad || undefined}
      onFocus={() => (focused.current = true)}
      onBlur={() => {
        focused.current = false;
        commit();
      }}
      onChange={(e) => {
        setText(e.target.value);
        const v = parseNumber(e.target.value);
        if (v !== null && withinLimits(v, limits) && v !== value) onChange(v);
      }}
      onKeyDown={(e) => {
        if ((e.key === "ArrowUp" || e.key === "ArrowDown") && !e.altKey) {
          e.preventDefault();
          const d = (step ?? 1) * (e.shiftKey ? 10 : 1) * (e.key === "ArrowUp" ? 1 : -1);
          const v = clampNumber(Number(((parsed ?? value) + d).toPrecision(12)), limits);
          setText(String(v));
          if (v !== value) onChange(v);
        } else if (e.key === "Enter") commit();
      }}
    />
  );
  if (!unit) return input;
  return (
    <span className="num-field">
      {input}
      <span className="num-unit" aria-hidden="true">
        {unit}
      </span>
    </span>
  );
}
