import {implementationOperation} from './implementation-query.mjs';
import {ChoiceError} from './choice-error.mjs';
import {supportsActionCard} from './action-coverage.mjs';
import {detailConflicts,detailIdentity,maxDetails} from './answer-details.mjs';

const aliasPattern=/^c[1-9][0-9]?p[1-9][0-9]?$/u;
export const recoveryReasons=Object.freeze([
 'passage-format','passage-unissued','passage-duplicate','manual-scope','card-eligibility','scope-conflict','implementation-evidence',
]);

function uncoveredScope(text,gaps) {
 return gaps.reduce((parts,gap)=>parts.flatMap(part=>part.split(gap)),[text])
  .map(part=>part.trim()).sort((a,b)=>b.length-a.length)[0];
}

function occurrences(text,quote) {
 const positions=[];
 for(let from=0;(from=text.indexOf(quote,from))!==-1;from+=quote.length)positions.push(from);
 return positions;
}

// Both source location and final visible identity matter. A gap crossing the
// operation boundary belongs to the original model, even if it names the target.
function operationGaps(query,slot,operation,gaps) {
 const rows=occurrences(query,slot.text),offset=slot.text.indexOf(operation.scope);
 const owned=[];
 for(const gap of gaps) {
  const positions=occurrences(query,gap);
  const intersects=rows.some(row=>positions.some(pos=>
   pos<row+offset+operation.scope.length && pos+gap.length>row+offset));
  if(!intersects)continue;
  if(rows.length!==1 || positions.length!==1 || !operation.scope.includes(gap) ||
     !gap.includes(operation.target))return null;
  // The parser bounds scope at the direct request and object. Every gap
  // must fit inside those bytes, including a gap equal to the entire row.
  owned.push(gap);
 }
 return owned;
}

function bindImplementation(mappings,extra,input,query) {
 const issued=new Map(input.cards.flatMap(card=>card.passages.map(p=>[p.id,card])));
 const slots=new Map(input.requirements.map(slot=>[slot.id,slot]));
 const rows=mappings.map(row=>Array.isArray(row)?[...row]:row);
 const gaps=new Set(extra),written=new Map(),recoveries=[];
 for(const row of rows) {
  if(!Array.isArray(row))continue;
  const slot=slots.get(row[0]),issuedScope=slot?.implementation;
  if(!issuedScope)continue;
  // A historical issuer may have included a broader span. Only its passage
  // IDs are inherited. Recompute permission to repair from the actual task.
  const operation=implementationOperation(query,slot.text);
  if(!operation)continue;
  const aliases=row.slice(1),{scope,remainder}=operation,{proofs}=issuedScope;
  const abstained=aliases.length===1 && (aliases[0]===null || aliases[0]==='ctx');
  if(!abstained && (!aliases.length || aliases.length>maxDetails || new Set(aliases).size!==aliases.length || aliases.some(id=>!issued.has(id))))continue;
  const owned=operationGaps(query,slot,operation,gaps);
  const capable=new Set(proofs.map(p=>p.id));
  const proven=aliases.some(id=>capable.has(id));
  // Only the model can allocate independent aliases. New packets give
  // separate actions distinct IDs. Older undivided rows do not establish
  // which action received a second alias, so retain the residual as a gap.
  const siblings=rows.filter(r=>r!==row && Array.isArray(r));
  const others=siblings.flatMap(r=>r.slice(1)).filter(id=>issued.has(id));
  const cards=new Set(others.map(id=>issued.get(id).id));
  const allowed=proofs.filter(p=>issued.has(p.id) && (cards.size<3 || cards.has(issued.get(p.id).id)));
  const selected=allowed.find(p=>aliases.includes(p.id)) ?? (new Set(proofs.map(p=>p.capability)).size===1 &&
   (allowed.find(p=>cards.has(issued.get(p.id).id)) ?? allowed.find(p=>issued.get(p.id).scope==='skill') ?? allowed[0]));
  const remainingGaps=[...gaps].filter(gap=>!owned?.includes(gap));
  const bindings=new Map();
  if(selected)bindings.set(selected.id,scope);
  const residualGaps=remainder.filter(part=>![...bindings.values()].includes(part)).flatMap(part=>{
   if(remainingGaps.some(gap=>gap.includes(part)))return [];
   return remainingGaps.reduce((parts,gap)=>parts.flatMap(text=>text.split(gap)),[part])
    .map(text=>text.trim()).filter(text=>text.length>=3 && /[\p{L}\p{N}]/u.test(text));
  });
  const conflicts=[...remainingGaps,...residualGaps,...siblings.filter(r=>r[1]===null && !slots.get(r[0])?.implementation).map(r=>slots.get(r[0])?.text).filter(Boolean)];
  const siblingKeys=new Set(siblings.flatMap(r=>r.slice(1).map(id=>detailIdentity(null,id,written.get(r[0])?.get(id)??slots.get(r[0])?.text))));
  const unsafeBinding=([id,text])=>siblingKeys.has(detailIdentity(null,id,text)) || conflicts.some(gap=>detailConflicts(query,text,gap));
  const sameClaim=selected && [...written.values()].some(previous=>previous.get(selected.id)===scope);
  if(sameClaim)bindings.delete(selected.id);
  const unsafe=[...bindings].some(unsafeBinding);
  if(!owned || !selected || others.length>=maxDetails || unsafe) {
   row.splice(1,Infinity,null);
   continue;
  }
  row.splice(1,Infinity,...(bindings.size?bindings.keys():['ctx']));
  for(const gap of owned)gaps.delete(gap);
  for(const gap of residualGaps)gaps.add(gap);
  written.set(slot.id,bindings);
  if(owned.length || !proven || bindings.size!==aliases.length)recoveries.push('implementation-evidence');
 }
 return {rows,gaps:[...gaps],written,recoveries};
}

/** Recover only a uniquely identified requirement row. Other rows must validate independently. */
export function bindCompactRows(retrieval, requirements, mappings, extra, input) {
 const expected=new Map(requirements.map(slot=>[slot.id,slot]));
 // Some archived responses pair issued passages with a null for the
 // uncovered subpart. Accept this only with its own unique, exact model gap.
 const identified=extra.filter(gap=>retrieval.query.indexOf(gap)===retrieval.query.lastIndexOf(gap));
 const normalized=mappings.map(row=>{
  if(!Array.isArray(row))return row;
  const [id,...aliases]=row,slot=expected.get(id);
  const references=aliases.filter(alias=>alias!==null);
  if(slot && !slot.actionId && !slot.manual && references.length &&
     aliases.length<=maxDetails && references.length===aliases.length-1 &&
     references.every(alias=>typeof alias==='string' && aliasPattern.test(alias)) &&
     identified.some(gap=>slot.text.includes(gap)))return [id,...references];
  return row;
 });
 const bound=input.requirements?.some(slot=>slot.implementation) ? bindImplementation(normalized,extra,input,retrieval.query) :
  {rows:normalized,gaps:extra,written:new Map()};
 const relevantGaps=bound.gaps.filter(gap=>retrieval.query.indexOf(gap)===retrieval.query.lastIndexOf(gap));
 const passages=new Map(input.cards.flatMap((card,index)=>card.passages.map(p=>[p.id,retrieval.candidates[index]])));
 const details=[], gaps=[...bound.gaps], coverage=[], recoveries=bound.recoveries??[];
 for(const mapping of bound.rows) {
  if (!Array.isArray(mapping) || !expected.has(mapping[0])) {
   throw new ChoiceError('detail-requirement','Invalid compact requirement');
  }
  const slot=expected.get(mapping[0]);
  expected.delete(slot.id);
  const [, ...aliases]=mapping;
  if (aliases.length===1 && aliases[0]==='ctx' && !slot.actionId && !slot.manual) continue;
  const omitted=aliases.length===1 && aliases[0]===null;
  const action=retrieval.actions?.find(item=>item.id===slot.actionId);
  const requirement=uncoveredScope(slot.text,relevantGaps);
  let recovery=null;
  if (!omitted) {
   if (slot.manual) recovery='manual-scope';
   else if (aliases.length<1 || aliases.length>maxDetails || aliases.some(alias=>typeof alias!=='string'||!aliasPattern.test(alias))) recovery='passage-format';
   else if (new Set(aliases).size!==aliases.length) recovery='passage-duplicate';
   else if (aliases.some(alias=>!passages.has(alias))) recovery='passage-unissued';
   else if (action && aliases.some(alias=>!supportsActionCard(action,passages.get(alias),true))) recovery='card-eligibility';
   else if (requirement.length<3) recovery='scope-conflict';
  }

  if (omitted || recovery) {
   gaps.push(slot.text);
   if (slot.actionId) coverage.push({actionId:slot.actionId,scenarioId:null});
   if (recovery) recoveries.push(recovery);
   continue;
  }

  const cardIds=new Set();
  for (const passageId of aliases) {
   const {id:scenarioId}=passages.get(passageId);
   details.push({scenarioId,actionId:slot.actionId,requirement:bound.written.get(slot.id)?.get(passageId)??requirement,passageId});
   cardIds.add(scenarioId);
  }
  if (slot.actionId) coverage.push({actionId:slot.actionId,scenarioIds:[...cardIds]});
 }
 const missingParts=[...new Set(gaps)].filter(gap=>!gaps.some(other=>other!==gap&&other.includes(gap)));
 return {details,missingParts,coverage,recoveries};
}
