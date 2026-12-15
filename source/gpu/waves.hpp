// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "core.hpp"
namespace dgo {
// Siblings need not all receive a full [-65,+65] window. Search one promising
// move for every position in a wave first; a cut avoids its siblings altogether.
// Only then batch the surviving siblings using the tighter alpha. Distinct
// root moves still all receive full windows: their advertised scores are exact.
struct Waves {
    struct Entry {
        U p,o;
        uint32_t pending,index;
        int8_t lo,hi;
    };
    struct Node {
        U p,o,m;
        int a,b,sign,best;
    };
    struct Scratch {
        std::vector<Lane> unique,child;
        std::vector<int32_t> map,values,replies;
        std::vector<Node> nodes;
    };
    static constexpr size_t slots=1U<<17;
    static constexpr size_t max_nodes=24576;
    std::vector<Entry> tt;
    std::array<Scratch,12> stack;
    std::vector<Lane> root;
    uint32_t wave=0;
    uint64_t hits=0,merged=0;
    int leafDepth=6;
    static size_t hash(U p,U o){
        return ((p*UINT64_C(0x9e3779b97f4a7c15))^(o*UINT64_C(0x94d049bb133111eb)))>>(64-17);
    }
    static U bestmove(Pos pos,U m,int left){
        if(!(m&(m-1)))return m;
        if(m&corners)return low(m&corners);
        // Endgame parity/mobility hint affects only ordering.
        U emptyMask=~(pos.p|pos.o);
        U odd=0;
        for(U base:{UINT64_C(0x0f0f0f0f),UINT64_C(0xf0f0f0f0),UINT64_C(0x0f0f0f0f00000000),UINT64_C(0xf0f0f0f000000000)})
            if(cnt(emptyMask&base)&1)odd|=base;
        if(left<=1)return pick((m&odd)?m&odd:m);
        int best=999;U x=0;
        for(U t=m;t;t&=t-1){
            U move=low(t);
            U reply=legal(play(pos,move));
            int rank=cnt(reply)*4+cnt(reply&corners)*5-(move&odd?3:0);
            if(rank<best){x=move;best=rank;}
        }
        return x;
    }
    // Scores at EXACT nodes are side-relative always. An upper bound may
    // only be consumed below alpha; a lower bound only at or above beta.
    void solve(Engine& e,const Lane* in,size_t n,int32_t* out,int left,Timeout& timeout) {
        if(n==0)return;
        if(left<0||left>=int(stack.size()))throw std::logic_error("invalid wave depth");
        timeout.check();
        auto& s=stack[left];
        s.map.resize(n);s.unique.clear();
        const uint32_t id=++wave;
        for(size_t i=0;i<n;i++){
            const Lane& q=in[i];
            auto& h=tt[hash(q.p,q.o)];
            if(h.p==q.p&&h.o==q.o){
                if(h.lo==h.hi || h.lo>=q.b){s.map[i]=-1;out[i]=h.lo;++hits;continue;}
                if(h.hi<=q.a){s.map[i]=-1;out[i]=h.hi;++hits;continue;}
                if(h.pending==id){
                    Lane& t=s.unique[h.index];
                    t.a=std::min(t.a,q.a);t.b=std::max(t.b,q.b);
                    s.map[i]=int32_t(h.index);++merged;continue;
                }
            }else h={q.p,q.o,0,0,-65,65};
            h.pending=id;h.index=uint32_t(s.unique.size());
            s.map[i]=int32_t(h.index);s.unique.push_back(q);
        }
        size_t m=s.unique.size();
        s.values.resize(m);
        if(!left){
            for(size_t j=0;j<m;j+=32768)
                e.runLanes(s.unique.data()+j,s.values.data()+j,std::min(size_t(32768),m-j),leafDepth,&timeout);
        }else{
            // Keeping one layer compact prevents exponential host allocation.
            for(size_t base=0;base<m;base+=max_nodes){
                timeout.check();
                size_t count=std::min(max_nodes,m-base);
                s.nodes.resize(count);s.child.clear();
                for(size_t j=0;j<count;j++){
                    const Lane& q=s.unique[base+j];
                    Pos b{q.p,q.o};U moves=legal(b);
                    int a=q.a,beta=q.b,sign=1;
                    if(!moves){b=swap(b);moves=legal(b);sign=-1;a=-q.b;beta=-q.a;}
                    if(!moves){
                        s.nodes[j]={0,0,0,0,0,0,0};
                        s.values[base+j]=-finalscore(b);continue;
                    }
                    U x=bestmove(b,moves,left);
                    s.nodes[j]={b.p,b.o,moves^x,a,beta,sign,-65};
                    Pos c=play(b,x);
                    s.child.push_back({c.p,c.o,-beta,-a});
                }
                s.replies.resize(s.child.size());
                solve(e,s.child.data(),s.child.size(),s.replies.data(),left-1,timeout);
                size_t pos=0;
                s.child.clear();
                for(size_t j=0;j<count;j++){
                    auto& p=s.nodes[j];
                    if(!p.sign)continue;
                    int v=-s.replies[pos++];
                    p.best=v;p.a=std::max(p.a,v);
                    if(p.a>=p.b){p.m=0;continue;}
                    for(U t=p.m;t;t&=t-1){
                        Pos c=play({p.p,p.o},low(t));
                        s.child.push_back({c.p,c.o,-p.b,-p.a});
                    }
                }
                s.replies.resize(s.child.size());
                solve(e,s.child.data(),s.child.size(),s.replies.data(),left-1,timeout);
                pos=0;
                for(size_t j=0;j<count;j++){
                    auto& p=s.nodes[j];
                    if(!p.sign)continue;
                    for(U t=p.m;t;t&=t-1)p.best=std::max(p.best,-s.replies[pos++]);
                    s.values[base+j]=p.sign*p.best;
                }
            }
        }
        for(size_t i=0;i<m;i++){
            const auto& q=s.unique[i];
            int v=s.values[i];
            auto& h=tt[hash(q.p,q.o)];
            if(h.p!=q.p||h.o!=q.o)h={q.p,q.o,0,0,-65,65};
            if(v<=q.a)h.hi=int8_t(std::min(v,int(h.hi)));
            else if(v>=q.b)h.lo=int8_t(std::max(v,int(h.lo)));
            else h.lo=h.hi=int8_t(v);
            if(h.lo>h.hi)throw std::runtime_error("contradictory proof bounds");
        }
        for(size_t i=0;i<n;i++)if(s.map[i]>=0)out[i]=s.values[size_t(s.map[i])];
    }
    void search(Engine& e,const std::vector<Pos>& boards,std::vector<int32_t>& result,int left,int tail,Timeout& timeout){
        leafDepth=tail;hits=merged=0;wave=0;
        tt.assign(slots,{});
        root.clear();root.reserve(boards.size());
        for(auto pos:boards)root.push_back({pos.p,pos.o,-65,65});
        result.resize(root.size());
        solve(e,root.data(),root.size(),result.data(),left-tail,timeout);
    }
};
} // namespace dgo
