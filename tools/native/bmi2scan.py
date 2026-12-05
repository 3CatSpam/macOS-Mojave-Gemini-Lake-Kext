import re,sys,json
import os
S=os.environ.get('NATIVE_WORK', os.path.join(os.environ.get('GLK_APPLE', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'apple')), 'work')+'/')
R64='rax rcx rdx rbx rsp rbp rsi rdi r8 r9 r10 r11 r12 r13 r14 r15'.split()
R32='eax ecx edx ebx esp ebp esi edi r8d r9d r10d r11d r12d r13d r14d r15d'.split()
def reg(r):
    r=r.strip().lstrip('%')
    if r in R64: return R64.index(r),64
    if r in R32: return R32.index(r),32
    return None
BMI=re.compile(r'^(shlx|shrx|sarx|bzhi|rorx|mulx|pdep|pext)([lq])$')
READ=re.compile(r'^(j(?!mp)|set|cmov|adc|sbb|pushf|rcl|rcr|lahf|into)')
WRITE_ALL=re.compile(r'^(add|sub|and|or|xor|cmp|test|neg|sbb_no)[bwlq]?$')
def load(name):
    ins=[]
    for l in open(S+name+'.dis'):
        p=l.rstrip('\n').split('\t')
        if len(p)>=3 and re.match(r'^[0-9a-f]{16}$',p[0]):
            a=int(p[0],16); b=bytes.fromhex(p[1].strip()); m=p[2].strip(); ops=p[3].strip() if len(p)>3 else ''
            ins.append((a,b,m,ops))
    return ins
def flags_dead(ins,i,which):
    # which: 'all' (shl/shr/sar change SZPC/O/A) or 'co' (ror changes CF/OF)
    for a,b,m,ops in ins[i+1:i+40]:
        if READ.match(m): return False
        if m.startswith(('call','ret')): return True
        if m.startswith('jmp') or m.startswith('ud2'): return False
        if WRITE_ALL.match(m): return True
        if which=='co' and re.match(r'^(inc|dec)',m): continue
    return False
def enc_shift(kind,r,w):  # kind ext: shl 4 shr 5 sar 7 ; D3 /ext
    ext={'shlx':4,'shrx':5,'sarx':7}[kind]
    rex=(0x48 if w==64 else 0x40)|(1 if r>=8 else 0)
    out=bytes([rex]) if rex!=0x40 else b''
    return out+bytes([0xD3,0xC0|(ext<<3)|(r&7)])
def enc_ror(r,w,imm):
    rex=(0x48 if w==64 else 0x40)|(1 if r>=8 else 0)
    return (bytes([rex]) if rex!=0x40 else b'')+bytes([0xC1,0xC0|(1<<3)|(r&7),imm])
def enc_mov(dst,src,w):  # mov src->dst : 89 /r  (modrm reg=src rm=dst)
    rex=(0x48 if w==64 else 0x40)|(4 if src>=8 else 0)|(1 if dst>=8 else 0)
    return (bytes([rex]) if rex!=0x40 else b'')+bytes([0x89,0xC0|((src&7)<<3)|(dst&7)])
def scan(name):
    ins=load(name); res=[]
    for i,(a,b,m,ops) in enumerate(ins):
        mm=BMI.match(m)
        if not mm: continue
        kind=mm.group(1); new=None; why=''
        o=[x.strip() for x in re.split(r',\s*(?![^()]*\))',ops)]
        if kind in('shlx','shrx','sarx') and len(o)==3:
            c,s,d=reg(o[0]),reg(o[1]),reg(o[2])
            if not(c and s and d): why='mem operand'
            elif c[0]!=1: why='count not in rcx'
            elif s[0]==d[0]:
                new=enc_shift(kind,d[0],d[1])
                if not flags_dead(ins,i,'all'): new=None; why='flags live'
            elif d[0]!=1:
                n2=enc_mov(d[0],s[0],d[1])+enc_shift(kind,d[0],d[1])
                if len(n2)<=len(b):
                    new=n2
                    if not flags_dead(ins,i,'all'): new=None; why='flags live'
                else: why='dst!=src too long'
            else: why='dst is rcx'
        elif kind=='rorx' and len(o)==3:
            imm=int(o[0].lstrip('$'),16) if o[0].startswith('$0x') else int(o[0].lstrip('$'))
            s,d=reg(o[1]),reg(o[2])
            if s and d:
                n2=(b'' if s[0]==d[0] else enc_mov(d[0],s[0],d[1]))+enc_ror(d[0],d[1],imm)
                if len(n2)<=len(b):
                    new=n2
                    if not flags_dead(ins,i,'co'): new=None; why='flags live'
                else: why='too long'
            else: why='mem operand'
        else: why=kind+' (no native form)'
        if new is not None: new=new+b'\x90'*(len(b)-len(new))
        res.append(dict(off=a,len=len(b),orig=b.hex(),m=m,ops=ops,new=new.hex() if new else None,why=why,idx=i))
    return ins,res
if __name__=='__main__':
    for name in sys.argv[1:]:
        ins,res=scan(name)
        json.dump(res,open(S+name+'-scan.json','w'))
        ok=sum(1 for r in res if r['new']); print(name,'total',len(res),'rewritable',ok)
        from collections import Counter; print(Counter(r['why'] for r in res if not r['new']).most_common())
