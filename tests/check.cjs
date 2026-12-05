const fs=require('fs'),path=require('path'),ts=require('typescript'),assert=require('assert');
const root=process.argv[2]||path.join(__dirname,'..','payload');
const manifest=require('../manifest.json'); let count=0;
for(const p of Object.keys(manifest)){
 const s=fs.readFileSync(path.join(root,p),'utf8');
 if(!p.endsWith('.tsx'))continue;
 const sf=ts.createSourceFile(p,s,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
 assert.equal(sf.parseDiagnostics.length,0,p+' parse errors');
 const tr=ts.transpileModule(s,{fileName:p,compilerOptions:{jsx:ts.JsxEmit.Preserve,target:ts.ScriptTarget.ES2022},reportDiagnostics:true});
 assert.equal(tr.diagnostics.filter(d=>d.category===ts.DiagnosticCategory.Error).length,0,p+' transpilation');
 function visit(n){
  if(ts.isIdentifier(n)){
   if(p.endsWith('/ai/page.tsx'))assert.notEqual(n.text,'useQuickAction');
   if(p.endsWith('/chat/page.tsx')||p.endsWith('/full-emoji-picker.tsx'))assert.notEqual(n.text,'module');
  }
  if(ts.isCatchClause(n)&&(p.endsWith('/devices/setup/page.tsx')||p.endsWith('/my-device-invitations/page.tsx')))assert.notEqual(n.variableDeclaration?.type?.kind,ts.SyntaxKind.AnyKeyword);
  ts.forEachChild(n,visit);
 }
 visit(sf);console.log('PASS parse/transpile and targeted AST checks:',p);count++;
}
assert.equal(count,11); console.log('PASS 11 TSX files. Full ESLint/typecheck/build still required.');
