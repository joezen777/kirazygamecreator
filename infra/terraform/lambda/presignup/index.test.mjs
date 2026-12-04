// Run: node infra/terraform/lambda/presignup/index.test.mjs   (exit 1 on failure)
import { isAllowed } from "./index.mjs";
const D="example.com"; let fail=0;
const cases = [["a.b@example.com",1],["A.B@EXAMPLE.COM",1],["x+tag@example.com",1],[" a@example.com ",1],
 ["a@evilexample.com",0],["a@example.com.evil.com",0],["a@sub.example.com",0],["a@example.co",0],["a@example.com@evil.com",0],
 ["a@evil.com@example.com",0],['"a@b"@example.com',0],["@example.com",0],["a@",0],["",0],[null,0],["a@example.com.",0],
 ["a b@example.com",0],["a@example.com\n",1],["a..b@example.com",0],[".a@example.com",0],["a@xn--example.com",0],["a@example．com",0]];
for (const [e,exp] of cases) { const got = isAllowed(e, D)?1:0; if (got!==exp) { fail++; console.log("FAIL", JSON.stringify(e), got); } }
console.log(fail ? `${fail} failures` : `all ${cases.length} cases pass`); process.exit(fail ? 1 : 0);
