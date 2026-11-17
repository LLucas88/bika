// Strict structural validation only. Caller must independently verify brand/filter scope.
export function sourceDateKey(value){
 const text=String(value??'');
 if(/^\d{8}$/.test(text))return text;
 const match=/^(\d{4})-(\d{2})-(\d{2})(?: 00:00:00)?$/.exec(text);
 return match?match.slice(1).join(''):'';
}
function flatten(value){
 if(!value||value.rows==null)return value;
 if(!Array.isArray(value.rows)||!Array.isArray(value.values)||value.rows.length!==value.values.length)throw new Error('pivot_dimensions_missing');
 if(!value.rows.length)return value;
 const dimensions=value.rows.find(r=>!r.total&&!r.subtotal)?.cells;
 if(!Array.isArray(dimensions)||!dimensions.length)throw new Error('pivot_dimensions_missing');
 const normalize=c=>({...structuredClone(c),value:null});
 const signature=JSON.stringify(dimensions.map(normalize));
 const columns=dimensions.map(c=>({cells:[normalize(c)],axis:'row'})).concat(value.columns);
 const values=[],summaries=[];
 value.rows.forEach((r,i)=>{
  if(r.total===true&&!r.subtotal&&r.cells.length===dimensions.length&&r.cells.every(c=>c===null)){
   summaries.push(r.cells.map(()=>({v:null})).concat(value.values[i]));return;
  }
  if(r.total||r.subtotal||!Array.isArray(r.cells)||JSON.stringify(r.cells.map(normalize))!==signature||r.cells.some(c=>!Object.hasOwn(c,'value')))throw new Error('pivot_dimensions_changed');
  values.push(r.cells.map(c=>({v:c.value})).concat(value.values[i]));
 });
 return {...value,columns,values,summaries};
}
export function tableHeaders(columns){
 const measure=columns.find(c=>c.axis!=='row'&&!c.total);
 const prefix=measure?.cells.length>1?measure.cells.slice(0,-1).map(c=>c.props?.label??'').join('_'):'';
 return columns.map(c=>c.axis==='row'?[prefix,c.cells[0].props?.label].filter(Boolean).join('_'):
  c.total?['总计',...c.cells.filter(Boolean).map(x=>x.value??x.props?.label??'')].join('_'):
  c.cells.map(x=>x?.value??x?.props?.label??'').join('_'));
}
export function assembleTable(pages){
 if(!Array.isArray(pages)||!pages.length)throw new Error('missing_pages');
 let columns,total,next=0,summary;const rows=[];
 for(const response of pages){
  if(response?.success!==true||response.data?.hasVisibility===false||response.data?.pollKey)throw new Error('query_not_complete');
  const v=flatten(response.data?.value),p=v?.page;
  if(!p||![p.offset,p.limit,p.count].every(Number.isSafeInteger)||p.offset<0||p.limit<=0||p.count<0||p.count>100000)throw new Error('invalid_pagination');
  if(!Array.isArray(v.columns)||!v.columns.length||v.columns.length>512||!Array.isArray(v.values))throw new Error('invalid_table');
  if(v.columns.some(c=>!Array.isArray(c.cells)||!c.cells.length||!c.cells.some(Boolean)||c.cells.some(x=>x==null?!c.total:x.props?.hasPermission!==true)))throw new Error('column_denied');
  if(total===undefined){total=p.count;columns=v.columns;}
  if(summary===undefined)summary=v.summaries??[];
  else if(JSON.stringify(summary)!==JSON.stringify(v.summaries??[]))throw new Error('summary_changed');
  if(p.count!==total||p.offset!==next||JSON.stringify(columns)!==JSON.stringify(v.columns))throw new Error('inconsistent_pages');
  if(v.values.length!==Math.min(p.limit,total-next))throw new Error('page_incomplete');
  for(const row of [...(v.summaries??[]),...v.values]){
   if(!Array.isArray(row)||row.length!==columns.length||row.some(c=>!c||typeof c!=='object'||!Object.hasOwn(c,'v')))throw new Error('invalid_cells');
  }
  rows.push(...structuredClone(v.values));
  next+=v.values.length;
 }
 if(next!==total)throw new Error('missing_pages');
 const combined=[...summary,...rows];
 return {columns:structuredClone(columns),rows:combined,row_count:combined.length,source_total:total,
  row_metadata:combined.map((_,i)=>({total:i<summary.length})),precision:'source_unchanged'};
}
