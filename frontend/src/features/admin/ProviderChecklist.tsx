import type { ProviderRef } from "../../types";

interface Props {
  providers: ProviderRef[];
  selected: number[];
  onChange: (ids: number[]) => void;
}

/** Provider checkboxes grouped by provider group, with a per-group "all" toggle. */
export default function ProviderChecklist({ providers, selected, onChange }: Props) {
  if (providers.length === 0) {
    return <p className="muted small">No providers yet. They are created when a CSV is uploaded.</p>;
  }

  const groups = new Map<string, ProviderRef[]>();
  for (const p of providers) groups.set(p.provider_group, [...(groups.get(p.provider_group) ?? []), p]);
  const isSelected = (id: number) => selected.includes(id);

  const toggle = (id: number) => onChange(isSelected(id) ? selected.filter((s) => s !== id) : [...selected, id]);
  const toggleGroup = (members: ProviderRef[], on: boolean) => {
    const ids = members.map((m) => m.id);
    onChange(on ? [...new Set([...selected, ...ids])] : selected.filter((s) => !ids.includes(s)));
  };

  return (
    <div className="provider-checklist">
      {[...groups.entries()].map(([group, members]) => {
        const allOn = members.every((m) => isSelected(m.id));
        return (
          <fieldset key={group}>
            <legend>
              <label className="inline">
                <input type="checkbox" checked={allOn} onChange={() => toggleGroup(members, !allOn)} />
                <strong>{group}</strong>
              </label>
            </legend>
            {members.map((p) => (
              <label key={p.id} className="inline">
                <input type="checkbox" checked={isSelected(p.id)} onChange={() => toggle(p.id)} />
                {p.name}
              </label>
            ))}
          </fieldset>
        );
      })}
    </div>
  );
}
