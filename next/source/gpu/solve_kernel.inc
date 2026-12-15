// SPDX-License-Identifier: GPL-3.0-or-later
R"CL(
// This source is compiled by the selected OpenCL 1.2 implementation.
// Each lane solves one independent nonselective subtree; alpha-beta is
// private to that lane. A pass swaps the window and sign, not the depth.
#define RAY(D,S,OP) do {                         \
    ulong x=(OP) & (src D (S));                   \
    x |= (OP) & (x D (S));                        \
    const ulong pair=(OP) & ((OP) D (S));         \
    x |= pair & (x D (2 * (S)));                  \
    x |= pair & (x D (2 * (S)));                  \
    acc |= PACK(x,D,S);                           \
} while(0)
#define DIRECTIONS \
    const ulong side=opp & 0x7e7e7e7e7e7e7e7eUL; \
    RAY(<<,1,side); RAY(>>,1,side); \
    RAY(<<,8,opp);  RAY(>>,8,opp);  \
    RAY(<<,7,side); RAY(>>,7,side); \
    RAY(<<,9,side); RAY(>>,9,side)
#define PACK(x,D,S) ((x) D (S))
inline ulong legal(ulong src, ulong opp) {
    ulong acc=0; DIRECTIONS; return acc & ~(src|opp);
}
#undef PACK
#define PACK(x,D,S) ((((x) D (S)) & own) ? (x) : 0UL)
inline ulong flipped(ulong src, ulong own, ulong opp) {
    ulong acc=0; DIRECTIONS; return acc;
}
#undef PACK
#undef DIRECTIONS
#undef RAY

inline int finalscore(ulong p, ulong o) {
    int np=(int)popcount(p), no=(int)popcount(o);
    return np>no?64-2*no:np<no?2*np-64:0;
}
inline int last_one(ulong p, ulong o) {
    const ulong one=~(p|o);
    ulong f=flipped(one,p,o);
    if (f) return 2*((int)popcount(p)+(int)popcount(f)+1)-64;
    f=flipped(one,o,p);
    if (f) return 2*((int)popcount(p)-(int)popcount(f))-64;
    return finalscore(p,o);
}

#define CORNERS 0x8100000000000081UL
#define XCSQ    0x42c300000000c342UL
inline ulong pick(ulong m) {
    ulong x=(m&CORNERS)?(m&CORNERS):(m&~XCSQ)?(m&~XCSQ):m;
    return x & (0UL-x);
}
typedef struct {
    ulong p, o, moves;
    int alpha, beta, best, sign;
} Frame;
typedef struct { ulong p,o; int a,b; } Lane;
// Last two empty squares: avoid building a full legal-move bitboard.
// Try both sides only when the current player must pass.
inline int exact2(ulong p,ulong o,int a,int b) {
    ulong e=~(p|o);
    ulong one=e & (0UL-e), two=e^one;
    int best=-65;
    ulong f=flipped(one,p,o);
    if(f) {
        best=-last_one(o^f,p|f|one);
        if(best>=b)return best;
    }
    f=flipped(two,p,o);
    if(f)best=max(best,-last_one(o^f,p|f|two));
    if(best!=-65)return best;
    f=flipped(one,o,p);
    if(f) {
        best=-last_one(p^f,o|f|one);
        if(best>=-a)return -best;
    }
    f=flipped(two,o,p);
    if(f)best=max(best,-last_one(p^f,o|f|two));
    return best==-65?finalscore(p,o):-best;
}
#define EXACT_FN(N,CHILD) \
inline int exact##N(ulong p,ulong o,int a,int b){ \
    ulong m=legal(p,o);int sign=1; \
    if(!m){m=legal(o,p);if(!m)return finalscore(p,o); \
        ulong t=p;p=o;o=t;int n=a;a=-b;b=-n;sign=-1;} \
    int best=-65; \
    do {ulong x=pick(m); m^=x; \
        ulong f=flipped(x,p,o); \
        int v=-exact##CHILD(o^f,p|f|x,-b,-a); \
        best=max(best,v);a=max(a,v); \
    }while(m && a<b); \
    return sign*best; \
}
EXACT_FN(3,2)
EXACT_FN(4,3)
EXACT_FN(5,4)
EXACT_FN(6,5)
#undef EXACT_FN
__kernel void solve_batch(__global const Lane *positions, __global int *results,
                          __global const short *weights, int depth) {
    const size_t gid=get_global_id(0);
    const Lane start=positions[gid];
    ulong p=start.p,o=start.o;
    int a=start.a,b=start.b;
    int remain=64-(int)popcount(p|o);
    if(remain==depth){
        int value;
        switch(remain){
        case 0: value=finalscore(p,o);break;
        case 1: value=last_one(p,o);break;
        case 2: value=exact2(p,o,a,b);break;
        case 3: value=exact3(p,o,a,b);break;
        case 4: value=exact4(p,o,a,b);break;
        case 5: value=exact5(p,o,a,b);break;
        default:value=exact6(p,o,a,b);break;
        }
        results[gid]=value;return;
    }
    int k=0,s=0;
    Frame stack[6];
    for (;;) {
        if (remain==0 || !p || !o) {
            s=finalscore(p,o);
        } else if (remain==1 && k<depth) {
            s=last_one(p,o);
        } else {
            ulong m=legal(p,o);
            int sign=1;
            if (!m) {
                m=legal(o,p);
                if (!m) {
                    s=finalscore(p,o);
                    goto pop;
                }
                if (k<depth) {
                    ulong tmp=p;p=o;o=tmp;
                    int t=a;a=-b;b=-t;sign=-1;
                }
            }
            if (k==depth) {
                s=static_eval(p,o,weights);
            } else {
                stack[k]=(Frame){p,o,m,a,b,-65,sign};
                goto descend;
            }
        }
pop:
        for (;;) {
            if (!k) { results[gid]=s;return; }
            --k;++remain;
            int v=-s;
            stack[k].best=max(stack[k].best,v);
            stack[k].alpha=max(stack[k].alpha,v);
            if(stack[k].moves && stack[k].alpha<stack[k].beta) break;
            s=stack[k].sign*stack[k].best;
        }
descend:
        {
            ulong move=pick(stack[k].moves);
            stack[k].moves ^= move;
            ulong f=flipped(move,stack[k].p,stack[k].o);
            p=stack[k].o ^ f;
            o=stack[k].p | f | move;
            a=-stack[k].beta;
            b=-stack[k].alpha;
            ++k;--remain;
        }
    }
}
)CL"
