/**
 * Whether the device list's bulk Delete may delete the selected devices, by
 * the one rule for which devices the Programmer may manage
 * (`deviceManagement.ts`): the running system's answer for every device
 * (GET /api/devices), asked again whenever the project's devices change,
 * keeping the last answer meanwhile.
 */
import { useEffect, useMemo, useState } from "react";
import * as api from "../../api/restClient";
import { answerFromDeviceList, mayManageDevice, type DeviceListRead } from "./deviceManagement";

export interface SelectionDeletable {
  /** Every selected device may be deleted, and there is one. */
  deletable: boolean;
  /** A selected device is product hardware, which is never deleted here. */
  hasProductHardware: boolean;
}

export function useSelectionDeletable(devices: unknown, selectedIds: ReadonlySet<string>): SelectionDeletable {
  const [read, setRead] = useState<DeviceListRead>(null);
  useEffect(() => {
    let active = true;
    api.listDevices().then((items) => {
      if (active) setRead(new Map(items.map((item) => [item.id, item.ownership])));
    }).catch(() => {
      if (active) setRead((known) => known ?? "failed");
    });
    return () => { active = false; };
  }, [devices]);
  return useMemo(() => {
    const answers = [...selectedIds].map((id) => answerFromDeviceList(read, id));
    return {
      deletable: answers.length > 0 && answers.every(mayManageDevice),
      hasProductHardware: answers.some((answer) => answer.kind === "running" && !mayManageDevice(answer)),
    };
  }, [read, selectedIds]);
}
