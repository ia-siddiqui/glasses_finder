import type { SizeInput, SizeRange } from "@/lib/query";

export type SizeField = "exact" | "min" | "max";

interface MeasurementControlProps {
  /** Used in element IDs, so it must be unique on the page. */
  id: string;
  label: string;
  value: SizeInput;
  limits: SizeRange;
  error?: { field: SizeField; message: string };
  onChange: (value: SizeInput) => void;
}

const MODE_LABELS: Record<SizeInput["mode"], string> = {
  exact: "Exact",
  range: "Range",
  any: "Any",
};

const FIELD_LABELS: Record<SizeField, string> = {
  exact: "Size in mm",
  min: "Minimum in mm",
  max: "Maximum in mm",
};

export function MeasurementControl(props: MeasurementControlProps) {
  const { id, label, value, limits, error, onChange } = props;
  const fields: SizeField[] =
    value.mode === "exact" ? ["exact"] : value.mode === "range" ? ["min", "max"] : [];

  const changeMode = (mode: SizeInput["mode"]) => {
    // An empty range starts as wide as possible, which also means "any size".
    const isEmpty = mode === "range" && !value.min && !value.max;
    const widest = { min: `${limits.min}`, max: `${limits.max}` };
    onChange({ ...value, mode, ...(isEmpty ? widest : {}) });
  };

  return (
    <fieldset>
      <legend>{label}</legend>
      <div className="choices">
        {(["exact", "range", "any"] as const).map((mode) => (
          <label key={mode} className="choice">
            <input
              type="radio"
              name={`${id}-mode`}
              checked={value.mode === mode}
              onChange={() => changeMode(mode)}
            />
            <span>{MODE_LABELS[mode]}</span>
          </label>
        ))}
      </div>
      {fields.length > 0 && (
        <div className="sizes">
          {fields.map((field) => (
          <div key={field}>
            <label htmlFor={`${id}-${field}`}>{FIELD_LABELS[field]}</label>
            <input
              id={`${id}-${field}`}
              type="text"
              inputMode="numeric"
              autoComplete="off"
              maxLength={3}
              value={value[field]}
              aria-invalid={error?.field === field}
              aria-describedby={`${id}-help`}
              onChange={(event) => onChange({ ...value, [field]: event.target.value })}
            />
          </div>
          ))}
        </div>
      )}
      <p id={`${id}-help`} className={error ? "error" : "hint"}>
        {error ? error.message : `Available from ${limits.min} to ${limits.max} mm`}
      </p>
    </fieldset>
  );
}
