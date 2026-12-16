import { readFile,writeFile } from "node:fs/promises";
import { resolve } from "node:path";
const fixturePath=process.argv[2] ? resolve(process.argv[2]) : new URL("./study-inputs.json",import.meta.url);
const fixture=JSON.parse(await readFile(fixturePath,"utf8"));
const template=await readFile(new URL("./study.html",import.meta.url),"utf8");
const {cases,sequences}=fixture;
if(!Array.isArray(cases)||cases.length!==12||!Array.isArray(sequences)||sequences.length!==4)throw new Error("Missing cases or prescribed sequences");
const safeCases=cases.map(({id,set,title,field,required_source,context,critical,annotations})=>({
  id,set,title,field,required_source,context,critical,
  annotations:annotations.map(({id,kind,source,text,qualifier})=>({id,kind,source,text,qualifier})),
}));
const safeSequences=sequences.map(({id,blocks})=>({id,blocks:blocks.map(({mode,set})=>({mode,set}))}));
const data=JSON.stringify({cases:safeCases,sequences:safeSequences}).replaceAll("<","\\u003c");
const marker="/* STUDY_FIXTURES */ null";
if(template.split(marker).length!==2)throw new Error("Invalid build marker");
const output=resolve(process.argv[3]??"target-review-study.html");
await writeFile(output,template.replace(marker,()=>data),{flag:"wx"});
console.log(output);
