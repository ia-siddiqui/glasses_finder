import type { CatalogueGroup } from "@/lib/generated-types";
import { GROUP_LABELS } from "@/lib/query";

interface GenderPickerProps {
  groups: readonly CatalogueGroup[];
  value: CatalogueGroup | null;
  onChange: (group: CatalogueGroup) => void;
}

export function GenderPicker({ groups, value, onChange }: GenderPickerProps) {
  return (
    <fieldset>
      <legend>Who are they for?</legend>
      <div className="choices">
        {groups.map((group) => (
          <label key={group} className="choice">
            <input
              type="radio"
              name="gender"
              value={group}
              checked={group === value}
              onChange={() => onChange(group)}
            />
            <span>{GROUP_LABELS[group]}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
