// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "waves.hpp"
#include <numeric>
#include <iomanip>
namespace dgo {
struct Answer {
    int depth=0, score=-65, move=65;
    bool exact=false;
    bool used_gpu=false;
    std::vector<std::pair<int,int>> scores;
    void add(int m,int v){
        if(v>score || (v==score && m<move)){score=v;move=m;}
        scores.emplace_back(m,v);
    }
};
// Parent reductions are never inferred from fail-high or fail-low bounds:
// independent subtrees receive [-65,+65], and each root score is exact at
// the requested depth. No selective pruning, transposition books or history.
struct Link{
    uint32_t n;
    int8_t sign;     // +1 normally, -1 when forced pass consumed before expansion
    int8_t gameover;
};
struct Frontier {
    std::vector<Pos> cur,next;
    std::vector<std::vector<Link>> levels;
    std::vector<int32_t> values;
    size_t cap=1048576;
    int max_tail=6;
    int wave_count=-1;
    size_t exact_chunk=32768, mid_chunk=8192;
    Waves waves;
    void solve(Engine& e,int left,bool exact,Timeout& timeout){
        // Descend to short independent subtrees, retaining enough lanes
        // to occupy a device even at small empty counts.
        int tail=std::min(left,exact?max_tail:2);
        if(exact&&left<=8)tail=std::min(max_tail,std::max(0,left-3));
        if(!exact&&left<=3)tail=std::max(0,left-2);
        levels.clear();
        const int active_waves=wave_count>=0 ? wave_count : (left<=10?0:left==11?2:5);
        int wave_depth=exact&&left>=10?std::min(active_waves,std::max(0,left-tail-1)):0;
        for(int i=left;i>tail+wave_depth;--i){
            levels.emplace_back();
            auto& level=levels.back();
            next.clear();
            next.reserve(std::min(cap,cur.size()*6));
            level.reserve(cur.size());
            for(Pos b:cur){
                timeout.tick();
                U m=legal(b);int sign=1;
                if(!m){b=swap(b);sign=-1;m=legal(b);}
                if(!m){level.push_back({0,1,int8_t(-finalscore(b))});continue;}
                level.push_back({uint32_t(cnt(m)),int8_t(sign),0});
                if(next.size()+size_t(cnt(m))>cap)throw Stopped{};
                for(;m;m&=m-1)next.push_back(play(b,low(m)));
            }
            cur.swap(next);
        }
        timeout.check();
        if(wave_depth){
            waves.search(e,cur,values,tail+wave_depth,tail,timeout);
        }else{
            values.resize(cur.size());
            const size_t chunk=exact?exact_chunk:mid_chunk;
            for(size_t j=0;j<cur.size();j+=chunk)
                e.run(cur.data()+j,values.data()+j,std::min(chunk,cur.size()-j),tail,&timeout);
        }
        // Terminal nodes may have no children, so reductions must not
        // overwrite the next unrelated child score. Use a separate output.
        std::vector<int32_t> reduction;
        for(size_t i=levels.size();i>0;--i){
            auto& level=levels[i-1];
            size_t index=0;
            reduction.resize(level.size());
            for(size_t j=0;j<level.size();++j){
                timeout.tick();
                auto l=level[j];
                if(!l.n){reduction[j]=l.gameover;continue;}
                int best=-65;
                for(uint32_t k=0;k<l.n;k++)best=std::max(best,-int(values[index++]));
                reduction[j]=l.sign*best;
            }
            values.swap(reduction);
        }
    }
};
inline Answer fixed(Engine& e,Pos b,int depth,Timeout& timeout,Frontier& frontier,bool force_cpu=false){
    Answer r;const int remain=empty(b);depth=std::min(depth,remain);
    r.depth=depth;
    r.exact=depth==remain;
    U m=legal(b);
    if(!m){
        if(!legal(swap(b))){r.exact=true;r.depth=remain;r.add(65,finalscore(b));return r;}
        auto ps=fixed(e,swap(b),depth,timeout,frontier,force_cpu);
        r.used_gpu=ps.used_gpu;r.add(64,-ps.score);return r;
    }
    if(depth==0)throw std::runtime_error("analysis depth must be at least 1");
    if(!e.eval.nf && !r.exact)throw std::runtime_error("midgame requests require --eval");
    if(!e.cl||force_cpu){
        for(;m;m&=m-1) {
            timeout.check();
            r.add(ctz(m),-reference(play(b,low(m)),depth-1,e.eval,-65,65,&timeout));
        }
    }else {
        frontier.cur.clear();
        for(U w=m;w;w&=w-1)frontier.cur.push_back(play(b,low(w)));
        uint64_t count=e.calls; frontier.solve(e,depth-1,r.exact,timeout);
        r.used_gpu=e.cl&&e.calls>count;
        size_t j=0;
        for(;m;m&=m-1)r.add(ctz(m),-int(frontier.values.at(j++)));
    }
    return r;
}
inline Answer analyze(Engine& e,Pos b,int ms,int requested,Frontier& frontier) {
    Timeout t;
    auto start=Clock::now();
    if(ms>0)t.stop=start+std::chrono::milliseconds(ms);
    int remain=empty(b);
    if(!e.eval.nf || ms==0 || !remain || requested==1) {
        int d=requested>0?std::min(requested,remain):remain;
        if(d>16)throw std::runtime_error("depth exceeds bounded workload; pass a lower depth or supply --eval");
        auto r=fixed(e,b,d,t,frontier);
        t.check();return r;
    }
    // For a timed request, finish the whole iteration or discard it.
    // A very short CPU one-ply pass avoids unbounded first-use GPU latency.
    int until=std::min(remain,requested>0?requested:16);
    Answer r=fixed(e,b,1,t,frontier,true);
    if(r.exact)return r;
    double last=0;
    bool attemptedExact=false;
    for(int depth=2;depth<=until;depth++){
        bool jump=(!attemptedExact&&until==remain&&remain<=12&&depth==2);
        auto tic=Clock::now();
        try {
            if(jump) {
                attemptedExact=true;
                auto a=fixed(e,b,remain,t,frontier);
                t.check();return a;
            }
            double budget=ms-elapsed(start);
            if(budget<=0 || (depth>=4&&last*2.0>budget))break;
            auto a=fixed(e,b,depth,t,frontier);
            t.check();r=std::move(a);
            last=elapsed(tic);
            if(r.exact)break;
        }catch(const Stopped&){break;}
    }
    return r;
}
inline std::string encode(const Answer& r,double ms,const Engine& e,uint64_t calls,uint64_t n){
    std::ostringstream out;
    std::string backend=r.used_gpu&&e.cl?e.device:"cpu";
    out<<"{\"move\":\""<<square(r.move)<<"\",\"score\":"<<r.score<<",\"depth\":"<<r.depth
       <<",\"ms\":"<<std::fixed<<std::setprecision(3)<<ms<<",\"exact\":"<<(r.exact?"true":"false")
       <<",\"backend\":\""<<backend<<"\",\"model\":\""<<e.eval.name
       <<"\",\"dispatches\":"<<calls<<",\"lanes\":"<<n<<",\"scores\":{";
    bool comma=false;
    for(const auto& kv:r.scores){if(comma)out<<',';comma=true;out<<'\"'<<square(kv.first)<<"\":"<<kv.second;}
    out<<"}}";return out.str();
}
} // dgo
