#!/usr/bin/env bash
# solution.md -> solution.html -> solution.pdf (2 pages, A4)
set -e
cd "$(dirname "$0")"
pandoc solution.md -f gfm -t html5 --standalone --metadata title="Kuku Promo Finder" \
  -c style.css -o solution.html
node -e "
const {chromium}=require('playwright');(async()=>{const b=await chromium.launch();const p=await b.newPage();
await p.goto('file://'+process.cwd()+'/solution.html');await p.pdf({path:'solution.pdf',format:'A4',
margin:{top:'10mm',bottom:'10mm',left:'11mm',right:'11mm'},printBackground:true});await b.close();})();"
