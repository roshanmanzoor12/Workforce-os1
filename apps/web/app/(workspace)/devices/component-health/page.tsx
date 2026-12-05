import { Suspense } from "react";
import DeviceComponentHealth from "@/components/devices/device-component-health";
export default function Page(){return <Suspense fallback={<p role="status">Loading device health…</p>}><DeviceComponentHealth/></Suspense>;}
