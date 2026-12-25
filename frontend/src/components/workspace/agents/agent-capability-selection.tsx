"use client";

import { useAgentToolGroups } from "@/core/agents";
import { capabilityCopy } from "@/core/capabilities/copy";
import { useCapabilityInstallations } from "@/core/capabilities/hooks";
import { useI18n } from "@/core/i18n/hooks";

function Selection({
  adapter,
  value,
  onChange,
}: {
  adapter: "mcp" | "skills";
  value: string[] | null;
  onChange: (value: string[] | null) => void;
}) {
  const { locale, t } = useI18n();
  const copy = capabilityCopy(locale);
  const query = useCapabilityInstallations(adapter);
  const items = (query.data?.items ?? []).filter(
    (item) => item.installed && item.selectable !== false,
  );
  const options = new Map(
    items.map((item) => [
      adapter === "skills" ? item.reference : item.id,
      item.name,
    ]),
  );
  for (const id of value ?? [])
    if (!options.has(id)) options.set(id, `${id} (${copy.unavailable})`);
  return (
    <fieldset className="space-y-2 rounded-lg border p-3">
      <legend className="type-supporting px-1 font-medium">
        {adapter === "mcp" ? copy.plugins : copy.skills}
      </legend>
      <label className="type-supporting flex items-center gap-2">
        <input
          type="checkbox"
          checked={value === null}
          onChange={(event) => onChange(event.target.checked ? null : [])}
        />
        {copy.all}
      </label>
      {query.isLoading && (
        <p className="text-muted-foreground type-compact">{t.common.loading}</p>
      )}
      {query.isError && (
        <p role="alert" className="text-destructive type-compact">
          {copy.adapterError}
        </p>
      )}
      {value !== null && (
        <div className="max-h-44 space-y-2 overflow-y-auto">
          {[...options].map(([id, name]) => (
            <label key={id} className="type-supporting flex items-center gap-2">
              <input
                type="checkbox"
                checked={value.includes(id)}
                onChange={(event) =>
                  onChange(
                    event.target.checked
                      ? [...value, id]
                      : value.filter((item) => item !== id),
                  )
                }
              />
              {name}
            </label>
          ))}
        </div>
      )}
    </fieldset>
  );
}

function ToolGroupSelection({
  value,
  onChange,
}: {
  value: string[] | null;
  onChange: (value: string[] | null) => void;
}) {
  const { t } = useI18n();
  const { toolGroups, isLoading, error } = useAgentToolGroups();
  const options = new Map(toolGroups.map((name) => [name, name]));
  for (const name of value ?? []) {
    if (!options.has(name)) {
      options.set(
        name,
        !isLoading && !error
          ? `${name} (${t.agents.settingsToolGroupUnavailable})`
          : name,
      );
    }
  }

  return (
    <fieldset className="space-y-2 rounded-lg border p-3">
      <legend className="type-supporting px-1 font-medium">
        {t.agents.settingsToolGroups}
      </legend>
      <p className="text-muted-foreground type-compact leading-5">
        {t.agents.settingsToolGroupsHint}
      </p>
      <label className="type-supporting flex items-center gap-2">
        <input
          type="checkbox"
          checked={value === null}
          onChange={(event) => onChange(event.target.checked ? null : [])}
        />
        {t.agents.settingsToolGroupsAll}
      </label>
      {isLoading && (
        <p className="text-muted-foreground type-compact">{t.common.loading}</p>
      )}
      {error && (
        <p role="alert" className="text-destructive type-compact">
          {t.agents.settingsToolGroupsLoadFailed}
        </p>
      )}
      {value !== null && (
        <div className="max-h-44 space-y-2 overflow-y-auto">
          {[...options].map(([name, label]) => (
            <label
              key={name}
              className="type-supporting flex items-center gap-2"
            >
              <input
                type="checkbox"
                checked={value.includes(name)}
                onChange={(event) =>
                  onChange(
                    event.target.checked
                      ? [...value, name]
                      : value.filter((item) => item !== name),
                  )
                }
              />
              {label}
            </label>
          ))}
        </div>
      )}
    </fieldset>
  );
}
export function AgentCapabilitySelection({
  plugins,
  skills,
  toolGroups,
  onPluginsChange,
  onSkillsChange,
  onToolGroupsChange,
}: {
  plugins: string[] | null;
  skills: string[] | null;
  toolGroups: string[] | null;
  onPluginsChange: (value: string[] | null) => void;
  onSkillsChange: (value: string[] | null) => void;
  onToolGroupsChange: (value: string[] | null) => void;
}) {
  const { locale } = useI18n();
  const copy = capabilityCopy(locale);
  return (
    <details className="space-y-3 rounded-lg border p-3">
      <summary className="type-supporting cursor-pointer font-medium">
        {copy.selectionTitle}
      </summary>
      <p className="text-muted-foreground type-compact leading-5">
        {copy.hint}
      </p>
      <Selection adapter="mcp" value={plugins} onChange={onPluginsChange} />
      <Selection adapter="skills" value={skills} onChange={onSkillsChange} />
      <ToolGroupSelection value={toolGroups} onChange={onToolGroupsChange} />
    </details>
  );
}
