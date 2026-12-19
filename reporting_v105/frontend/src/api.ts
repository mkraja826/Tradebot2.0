export const endpoints = {intelligence:'/api/gold/intelligence',overview:'/api/isolated/overview',performance:'/api/isolated/performance',execution:'/api/current-execution',health:'/api/system-health',chart:'/api/chart-desk'} as const;
export type Endpoint = keyof typeof endpoints;
export async function readEndpoint(key:Endpoint,signal:AbortSignal):Promise<unknown>{
 const r=await fetch(endpoints[key],{credentials:'same-origin',cache:'no-store',signal});
 if(!r.ok)throw new Error('HTTP '+r.status);
 return r.json();
}
