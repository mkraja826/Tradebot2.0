import {fmt} from './Terminal'
import type {Report} from './report'
export function Archive({data}:{data:Report|null}){
 if(!data)return <section><h2>Historical Gold V2.2</h2><p>Archive unavailable</p></section>
 const rows:Report[]=data.trades
 return <section><details><summary>Historical Gold V2.2 · {rows.length} exits before funding</summary>
 <p>Archived strategy names and fees. Funding and wallet reconciliation remain unknown. Excluded from current execution totals and controls.</p>
 <div className="table-scroll"><table><thead><tr>{['Closed UTC','Historical strategy','Direction','Gross','Fees','Net before funding'].map(k=><th key={k}>{k}</th>)}</tr></thead>
 <tbody>{rows.slice().sort((a,b)=>b.closed-a.closed).map((r,i)=><tr key={i}>
 <td>{new Date(r.closed*1000).toISOString()}</td><td>{r.strategy}</td><td>{r.direction??'—'}</td>
 <td>{fmt(r.gross_pnl)}</td><td>{fmt(r.fees)}</td><td>{fmt(r.net_before_funding)}</td></tr>)}</tbody></table></div>
 </details></section>
}
