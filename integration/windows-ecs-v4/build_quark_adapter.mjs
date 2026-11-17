import {adaptPartialCategory} from './partial_category.mjs';
// Local adapter copy: preserve original collector files and its filter/dimension logic.
import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {adaptPrecisionMarketingDate} from './source_date_rules.mjs';
import {adaptCompetitorRecycle} from './source_recycle.mjs';
import {adaptVerifiedEmpty} from './verified_empty.mjs';
import {adaptSourceTabScope} from './source_tab_scope.mjs';
import {adaptSourceCategory} from './source_category.mjs';
export async function buildAdapter(root,state,brand){
 const dest=path.join(state,'adapter-source');
 await fs.mkdir(dest,{recursive:true});
 for(const entry of await fs.readdir(path.join(root,'src'),{withFileTypes:true}))
  if(entry.isFile()&&entry.name.endsWith('.mjs'))await fs.copyFile(path.join(root,'src',entry.name),path.join(dest,entry.name));
 const file=path.join(dest,'scraper.mjs');let text=await fs.readFile(file,'utf8');
 text=adaptSourceTabScope(text);
 if(brand==='演示品牌乙')text=adaptPartialCategory(text);
 text=adaptPrecisionMarketingDate(text);
 text=adaptCompetitorRecycle(text);
 text=adaptVerifiedEmpty(text);
 const diagAnchor='        queryEmpty = pageState.queryEmpty;';
 if(text.split(diagAnchor).length!==2)throw Error('table_diagnostic_anchor_changed');
 text=text.replace(diagAnchor, `        if(config.reportTableState)await config.reportTableState({section:section.name,tab:tabName,
          cards:activeCards.map(c=>({id:c.id,matrix:c.hasMatrix,empty:c.empty,loading:c.loading})),
          queryEmpty:pageState.queryEmpty,queryFailed:pageState.queryFailed,loading:pageState.loading});
`+diagAnchor);

 text=`import {shouldRecycleReport,assertRecycledScope} from ${JSON.stringify(new URL('./source_recycle.mjs',import.meta.url).href)};\n`+text;
 text=`import {sourceCategoryFromApi} from ${JSON.stringify(new URL('./source_category.mjs',import.meta.url).href)};\n`+text;
 text=`import {partialBrand,missingForTab,keepAvailableCards,approvedUnavailable} from ${JSON.stringify(new URL('./partial_category.mjs',import.meta.url).href)};\n`+text;
 const captureAnchor='  async function captureTab(section, tabName) {';
 if(text.split(captureAnchor).length!==2)throw Error('precision_capture_anchor_changed');
 text=text.replace(captureAnchor,captureAnchor+`
    if(config.apiCapture){
      const sourceDataset=await captureVerifiedSourceTab({page,reportFrame,section,tabName,apiCapture:config.apiCapture,brand:checkpoint.brand});
      if(sourceDataset){
        checkpoint.datasets=checkpoint.datasets.filter(d=>!(d.section===section.name&&d.tab===tabName));
        checkpoint.datasets.push(sourceDataset);await saveCheckpoint();return [sourceDataset];
      }
    }
    if(section.name==='会员营销活动' && tabName==='精准营销' && config.apiCapture){
      const dataset=await capturePrecisionMarketing({page,reportFrame,section,apiCapture:config.apiCapture,brand:checkpoint.brand});
      checkpoint.datasets=checkpoint.datasets.filter(d=>!(d.section===section.name&&d.tab===tabName));
      checkpoint.datasets.push(dataset);await saveCheckpoint();return [dataset];
    }
 `);
 text=`import {captureVerifiedSourceTab} from ${JSON.stringify(new URL('./source_tab_capture.mjs',import.meta.url).href)};\n`+text;
 text=`import {capturePrecisionMarketing} from ${JSON.stringify(new URL('./precision_marketing.mjs',import.meta.url).href)};\n`+text;
 text=`import {sourceDateKey} from ${JSON.stringify(new URL('./quark_table.mjs',import.meta.url).href)};\n`+text;
 const dateCheck="String(row[dateIndex]).replace(/\\D/g, '') !== actualDate";
 if(text.split(dateCheck).length!==2)throw new Error('collector_date_anchor_changed');
 text=text.replace(dateCheck,'sourceDateKey(row[dateIndex]) !== actualDate');
 text=text.replace('from "playwright-core"',`from ${JSON.stringify(pathToFileURL(path.join(root,'node_modules/playwright-core/index.mjs')).href)}`);
 const anchor='    let current = await extractVisible(cardId);';
 if(text.split(anchor).length!==2)throw new Error('collector_adapter_anchor_changed');
 text=text.replace(anchor,`    if (config.apiCapture) {
      const visible = await extractVisible(cardId);
      if (!visible) throw new Error('api_table_not_visible');
      if(config.excludedTableTitlePrefixes.some(prefix=>visible.title.startsWith(prefix)))return {skipped:true,cardId,title:visible.title,status:'excluded'};
      const raw = await config.apiCapture(cardId, visible);
      const dataset = {section:section.name,tab:tabName,cardId,title:displayTableTitle(visible.title,tabName),
        headers:raw.headers,rows:raw.rows.map(row=>row.map(cell=>cell.v)),total:raw.row_count,
        status:raw.row_count?'complete':'empty',failureReason:'',filters,latestDateSelection,
        sourceColumns:raw.columns,rowMetadata:raw.row_metadata,sourceTotal:raw.source_total,
        precision:'source_unchanged',extractionMethod:'quark_api'};
      if(persist){checkpoint.datasets=checkpoint.datasets.filter(d=>!(d.section===dataset.section&&d.tab===dataset.tab&&d.cardId===cardId));
        checkpoint.datasets.push(dataset);await saveCheckpoint();}
      return {cardId,title:dataset.title,total:dataset.total,rows:dataset.rows.length,cols:dataset.headers.length,
        status:dataset.status,failureReason:'',dataset:persist?undefined:dataset};
    }
`+anchor);
 await fs.writeFile(file,text);
 const dimensionsFile=path.join(dest,'collection_dimensions.mjs');
 const dimensions=await fs.readFile(dimensionsFile,'utf8');
 if(dimensions.split('    rows,\n    total,').length!==2)throw new Error('dimension_adapter_anchor_changed');
 await fs.writeFile(dimensionsFile,dimensions.replace('    rows,\n    total,',
  '    rows,\n    rowMetadata: slices.flatMap(({dataset})=>dataset.rows.length?(dataset.rowMetadata??[]):[]),\n    sourceTotal: slices.reduce((sum,{dataset})=>sum+(dataset.rows.length?(dataset.sourceTotal??0):0),0),\n    total,'));
 return pathToFileURL(file).href;
}
