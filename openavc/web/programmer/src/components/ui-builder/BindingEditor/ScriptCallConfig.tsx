/** An action that calls a script function: the function, picked from the
 *  enabled scripts, and a box for each parameter it declares. A name is typed
 *  while there are no functions to pick from. */

import { useEffect, useState, type CSSProperties } from "react";
import * as api from "../../../api/restClient";
import { ParamInput } from "../../shared/ParamInput";
import { SearchableSelect } from "../../shared/SearchableSelect";
import { labelStyle } from "./actionStyles";
import type { EventToken } from "./eventTokens";
import { NamedValueRows } from "./NamedValueRows";
import { ParamCaption } from "./ParamCaption";
import { coerceForParam, functionCalled, functionGroups, qualifiedName, scriptParamDef, splitValues } from "./scriptParams";

type Action = Record<string, unknown>;

interface ScriptCallConfigProps {
  value: Action | null;
  onChange: (v: Action) => void;
  eventTokens?: EventToken[];
}

const UNDER: CSSProperties = { fontSize: 11, marginTop: 3, paddingLeft: 2 };

/** The functions the enabled scripts offer, and whether they have arrived. A
 *  request that fails counts as none, which leaves the name to be typed. */
function useScriptFunctions(): { functions: api.ScriptFunction[]; loaded: boolean } {
  const [functions, setFunctions] = useState<api.ScriptFunction[]>([]);
  const [loaded, setLoaded] = useState(false);
  useEffect(() => {
    api.getScriptFunctions()
      .then(setFunctions)
      .catch(() => {})
      .finally(() => setLoaded(true));
  }, []);
  return { functions, loaded };
}

interface FunctionPickerProps {
  functions: api.ScriptFunction[];
  name: string;
  called: api.ScriptFunction | undefined;
  onPick: (fn: api.ScriptFunction | undefined) => void;
}

function FunctionPicker({ functions, name, called, onPick }: FunctionPickerProps) {
  return (
    <div>
      <label style={labelStyle}>Function</label>
      <SearchableSelect
        value={called ? qualifiedName(called) : ""}
        onChange={(picked) => onPick(functions.find((fn) => qualifiedName(fn) === picked))}
        groups={functionGroups(functions)}
        placeholder="Select function..."
        searchPlaceholder="Search functions..."
        testId="script-function-picker"
      />
      {name && !called && (
        <div style={{ ...UNDER, color: "#f59e0b" }}>
          No enabled script defines <code>{name}</code>. Pressing this does nothing.
        </div>
      )}
    </div>
  );
}

function FunctionName({ name, none, onType }: { name: string; none: boolean; onType: (name: string) => void }) {
  return (
    <div>
      <label style={labelStyle}>Function Name</label>
      <input
        value={name}
        onChange={(e) => onType(e.target.value)}
        placeholder="my_function"
        style={{ width: "100%", padding: "4px 6px", fontSize: "var(--font-size-sm)" }}
      />
      {none && (
        <div style={{ ...UNDER, color: "var(--text-muted)" }}>
          No callable functions found. A control calls a plain function in an
          enabled script, not an <code>@on_event</code> handler.
        </div>
      )}
    </div>
  );
}

interface FunctionParamsProps {
  declared: api.ScriptFunctionParam[];
  /** The function takes values it does not declare, or is not known here. */
  takesOthers: boolean;
  params: Record<string, unknown>;
  onParams: (params: Record<string, unknown>) => void;
  eventTokens?: EventToken[];
}

function FunctionParams({ declared, takesOthers, params, onParams, eventTokens }: FunctionParamsProps) {
  const { own, extra } = splitValues(params, declared);
  const anyDeclared = declared.length > 0;
  return (
    <>
      {anyDeclared && (
        <div>
          <label style={labelStyle}>Parameters</label>
          {declared.map((param) => (
            <div key={param.name} style={{ marginBottom: 6 }}>
              <ParamCaption shown={param.name} param={param} />
              <ParamInput
                def={scriptParamDef(param)}
                value={String(params[param.name] ?? "")}
                onChange={(typed) => onParams({ ...params, [param.name]: coerceForParam(typed, param) })}
                values={params}
                allowDynamic
                eventContext={eventTokens}
                placeholder={`Enter ${param.name}...`}
                style={{ flex: 1 }}
              />
            </div>
          ))}
        </div>
      )}
      {takesOthers && (
        <div>
          <label style={labelStyle}>{anyDeclared ? "Other parameters" : "Parameters"}</label>
          <NamedValueRows
            values={extra}
            onChange={(next) => onParams({ ...own, ...next })}
            eventTokens={eventTokens}
            keyPlaceholder="name"
            addLabel="Add parameter"
          />
        </div>
      )}
    </>
  );
}

/** The action's function, its script and the values it passes, as held. */
function called(value: Action | null): { name: string; script: string; params: Record<string, unknown> } {
  const { function: name, script, params } = value ?? {};
  return { name: String(name || ""), script: String(script || ""), params: (params as Record<string, unknown>) ?? {} };
}

export function ScriptCallConfig({ value, onChange, eventTokens }: ScriptCallConfigProps) {
  const { functions, loaded } = useScriptFunctions();
  const { name, script, params } = called(value);
  const fn = functionCalled(functions, name, script);
  const write = (fields: Action) => onChange({ action: "script.call", ...fields });

  // Parameters belong to the function that declared them, so CHOOSING a
  // different one drops them rather than carrying names the new one refuses.
  const pick = (picked: api.ScriptFunction | undefined) =>
    write({ function: picked?.function ?? "", params: {}, ...(picked && { script: picked.script }) });
  // Typing a name is not choosing a different function: the field changes on
  // every keystroke, so clearing there would empty the parameters letter by
  // letter while somebody fixes a typo.
  const type = (typed: string) => write({ function: typed, params });

  return (
    <>
      {functions.length > 0 ? (
        <FunctionPicker functions={functions} name={name} called={fn} onPick={pick} />
      ) : (
        <FunctionName name={name} none={loaded} onType={type} />
      )}
      <FunctionParams
        declared={fn?.params ?? []}
        takesOthers={fn ? fn.accepts_extra : name !== ""}
        params={params}
        onParams={(next) => write({ function: name, ...(script && { script }), params: next })}
        eventTokens={eventTokens}
      />
    </>
  );
}
