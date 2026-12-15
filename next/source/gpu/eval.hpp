// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
#include <cstdint>
#include <fstream>
#include <sstream>
#include <vector>
#include <stdexcept>
#include <string>
#include <array>
#include "edax_pattern.h"
#include "ega_tables.h"

#ifdef _MSC_VER
#include <intrin.h>
#endif
namespace dgo {
using U=uint64_t;
#ifdef _MSC_VER
inline int cnt(U b){ return int(__popcnt64(b)); }
inline int ctz(U b){ unsigned long n=0; _BitScanForward64(&n,b); return int(n); }
#else
inline int cnt(U b){return __builtin_popcountll(b);}
inline int ctz(U b){return __builtin_ctzll(b);}
#endif
struct Pos {U p,o;};
static_assert(sizeof(Pos)==16);
inline int empty(Pos x){return 64-cnt(x.p|x.o);}
inline int finalscore(Pos b){
    int d=cnt(b.p)-cnt(b.o);
    return d==0?0:d+(d>0?1:-1)*empty(b);
}
struct Eval {
    std::vector<int16_t> weights;
    std::array<std::array<uint8_t,11>,64> f{};
    std::array<int,65> offset{};
    int nf=0, stride=0, scale=0;
    std::string name="exact-only";
    void load(const std::string& path) {
        if(path.empty())return;
        std::ifstream file(path,std::ios::binary|std::ios::ate);
        if(!file)throw std::runtime_error("cannot read model "+path);
        long long size=file.tellg();file.seekg(0);
        if(size==612425LL*60*2){
            nf=64;stride=612425;scale=32;name="ega7.8.4";
            for(int i=0;i<nf;i++)std::copy_n(EGA_F2X[i],11,f[i].begin());
            std::copy_n(EGA_OFFSET,nf+1,offset.begin());
            weights.resize(stride*60);
            if(!file.read((char*)weights.data(),size))throw std::runtime_error("short EGA model");
            return;
        }
        if(size!=28+114364LL*61*2)throw std::runtime_error("expected Edax eval.dat or unpacked Egaroucid 7.8.4");
        char header[28]{};
        if(!file.read(header,28))throw std::runtime_error("short Edax header");
        std::string magic(header,8);
        const bool big=magic=="EDAXEVAL";
        if (magic!="XADELAVE"&&!big)throw std::runtime_error("invalid Edax header");
        nf=46;stride=226315;scale=128;name="edax";
        // Expand each mirror-equivalent pattern once at startup. Bitboards
        // are always relative to the mover, so no second colour table.
        int groups[13]={4,4,4,4,4,4,4,2,4,4,4,4,1};
        int p3[11]={1};for(int i=1;i<11;i++)p3[i]=3*p3[i-1];
        const int c9[]={0,2,1,4,3,5,7,6,8};
        const int c10[]={9,8,7,6,4,5,3,2,1,0};
        std::vector<int> map(stride);
        int full=0,packed=0,row=0;
        for(int g=0;g<13;g++){
            int n=g==12?0:EDAX_F2X[row][0];
            for(int i=0;i<groups[g];++i,++row){
                offset[row]=full;
                if(row<nf)std::copy_n(EDAX_F2X[row],11,f[row].begin());
            }
            for(int a=0;a<p3[n];a++){
                int mirror=0;
                for(int j=0;j<n;j++){
                    int src=g==0?c9[j]:g==1?c10[j]:n-1-j;
                    mirror+=((a/p3[src])%3)*p3[j];
                }
                map[full+a]=mirror<a?map[full+mirror]:packed++;
            }
            full+=p3[n];
        }
        if(packed!=114364 || full!=stride)throw std::runtime_error("pattern size");
        weights.resize(stride*61);
        std::vector<int16_t> w(packed);
        for(int ply=0;ply<=60;ply++){
            if(!file.read((char*)w.data(),packed*2))throw std::runtime_error("short Edax model");
            if(big)for(auto& x:w)x=(int16_t)((uint16_t(x)>>8)|(uint16_t(x)<<8));
            for(int i=0;i<stride;i++)weights[ply*stride+i]=w[map[i]];
        }
    }
    int score(Pos b) const {
        if(!nf)throw std::logic_error("no model: only full solves allowed");
        int ply=std::clamp(60-empty(b),0,nf==64?59:60);
        auto w=weights.data()+ply*stride;
        int val=w[offset[nf]+(nf==64?cnt(b.p):0)];
        for(int i=0;i<nf;i++){
            int idx=0;
            for(int k=1;k<=f[i][0];k++){
                U bit=U(1)<<f[i][k];
                idx=idx*3+((b.p&bit)?0:(b.o&bit)?1:2);
            }
            val+=w[offset[i]+idx];
        }
        return std::clamp((val+(val>0?scale/2:-scale/2))/scale,-63,63);
    }
    std::string kernel_source()const{
        // Literal displacements and power-of-three coefficients enable the
        // driver to fold shifts, share subexpressions, and remove nested loops.
        std::ostringstream s;
        s<<"inline int static_eval(ulong p,ulong o,__global const short *w){\n";
        if(!nf)s<<"return 1000;\n"; // guarded: exact solves must never reach an evaluation
        else{
            s<<"w+=clamp((int)popcount(p|o)-4,0,"<<(nf==64?59:60)<<")*"<<stride<<";\n";
            s<<"int v=w["<<offset[nf]<<(nf==64?"+popcount(p)":"")<<"];\n";
            s<<"#define D(X) (2-2*(int)((p>>(X))&1UL)-(int)((o>>(X))&1UL))\n";
            for(int i=0;i<nf;i++){
                s<<"v+=w["<<offset[i];
                for(int k=f[i][0],m=1;k>0;k--,m*=3)s<<"+"<<m<<"*D("<<int(f[i][k])<<")";
                s<<"];\n";
            }
            s<<"#undef D\nreturn clamp((v + (v>0?"<<scale/2<<":-"<<scale/2<<"))/"<<scale<<",-63,63);\n";
        }
        s<<"}\n";
        s<<
#include "solve_kernel.inc"
        ;
        return s.str();
    }
};
} // namespace
