import {decodePerformance,type Ledger} from './ledger';
export async function fetchLedger(signal?:AbortSignal):Promise<Ledger>{
 const response=await fetch('/api/isolated/performance',{method:'GET',credentials:'same-origin',cache:'no-store',signal});
 if(!response.ok)throw new Error('Broker performance unavailable ('+response.status+')');
 return decodePerformance(await response.json());
}
