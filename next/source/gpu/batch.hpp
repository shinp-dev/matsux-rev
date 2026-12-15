// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "analysis.hpp"
#include <string_view>
#include <map>

namespace dgo {
// A bounded, all-or-error request. The caller retains the order of every
// position. Avoid topic-specific JSON dependencies in the Windows build.
inline std::vector<Pos> read_batch(std::string_view sv) {
    std::vector<Pos> result;
    auto skip=[&](){
        const size_t i=sv.find_first_not_of(" \t\r\n");
        if(i==std::string_view::npos)throw std::runtime_error("truncated boards");
        sv.remove_prefix(i);
    };
    skip();if(sv.front()!='[')throw std::runtime_error("boards array expected");
    sv.remove_prefix(1);
    for(;;){
        skip();if(sv.front()!='"')throw std::runtime_error("expected board");
        size_t q=sv.find('"',1);
        if(q==std::string_view::npos)throw std::runtime_error("missing board quote");
        if(result.size()>=256)throw std::runtime_error("batch exceeds 256 positions");
        result.push_back(parse(std::string(sv.substr(1,q-1))));
        sv.remove_prefix(q+1);skip();
        if(sv.front()==']')break;
        if(sv.front()!=',')throw std::runtime_error("bad board separator");
        sv.remove_prefix(1);
    }
    return result;
}
inline std::string profile_json(const Engine& e,double g0,uint64_t c0,bool details){
    std::ostringstream s;
    s<<",\"cpu_lanes\":"<<(e.cpu_lanes-c0);
    if(details){
        s<<",\"opencl_wall_ms\":"<<std::fixed<<std::setprecision(3)<<(e.gpu_ms-g0)
         <<",\"launch_sizes\":[";
        for(size_t j=0;j<e.launch_sizes.size();++j){if(j)s<<',';s<<e.launch_sizes[j];}
        s<<"]";
    }
    return s.str();
}
struct Order { size_t idx; Pos pos; U moves; int sign; };
// A batch groups unrelated requests by depth/terminal condition. Each task
// contributes every legal root move. A pass swaps the perspective but takes
// no depth. A single result is not emitted until every reduction completed.
inline std::string solve_batch_json(Engine& e,Frontier& f,const std::vector<Pos>& boards,int depth,bool profile) {
    auto start=Clock::now();Timeout t;
    const double g0=e.gpu_ms;
    const uint64_t n0=e.lanes,c0=e.calls,small0=e.cpu_lanes;
    std::vector<Answer> answers(boards.size());
    std::map<std::pair<int,bool>,std::vector<Order>> groups;
    for(size_t i=0;i<boards.size();++i){
        Pos b=boards[i];
        const int d=depth?std::min(empty(b),depth):empty(b);
        if(d>16)throw std::runtime_error("batch depth exceeds 16");
        Answer& r=answers[i];
        U m=legal(b);int sign=1;
        if(!m){b=swap(b);m=legal(b);sign=-1;}
        if(!m){r.add(65,finalscore(boards[i]));r.depth=empty(b);r.exact=true;continue;}
        r.depth=d;r.exact=d==empty(b);
        if(!e.eval.nf&&!r.exact)throw std::runtime_error("batch midgame requires --eval");
        groups[{d,r.exact}].push_back({i,b,m,sign});
    }
    for(auto& g:groups){
        const int d=g.first.first;const bool exact=g.first.second;
        auto& rows=g.second;
        // Keep interim breadth and wall time bounded. Deep groups may be
        // split further on the pre-existing 1M-node safety cap.
        auto solve_group=[&](auto&& self,size_t base,size_t end)->void{
            if(!e.cl){
                for(size_t j=base;j<end;++j){
                    size_t id=rows[j].idx;
                    answers[id]=fixed(e,boards[id],d,t,f,true);
                }
                return;
            }
            f.cur.clear();
            for(size_t j=base;j<end;++j)for(U m=rows[j].moves;m;m&=m-1)
                f.cur.push_back(play(rows[j].pos,low(m)));
            uint64_t calls=e.calls;
            try{f.solve(e,d-1,exact,t);}
            catch(const Stopped&){
                if(end-base==1)throw;
                size_t mid=base+(end-base)/2;
                self(self,base,mid);self(self,mid,end);return;
            }
            size_t k=0;
            for(size_t j=base;j<end;++j){
                auto& order=rows[j];auto& r=answers[order.idx];
                r.used_gpu=e.cl&&e.calls>calls;
                int v=-65;
                for(U m=order.moves;m;m&=m-1){
                    int value=-f.values.at(k++);
                    if(order.sign>0)r.add(ctz(m),value);
                    else v=std::max(v,value);
                }
                if(order.sign<0)r.add(64,-v);
            }
            if(k!=f.values.size())throw std::logic_error("batch cardinality mismatch");
        };
        size_t step=exact?(d<=10?64:d<=12?16:4):(d<=4?64:d==5?16:d==6?4:1);
        for(size_t j=0;j<rows.size();j+=step)solve_group(solve_group,j,std::min(j+step,rows.size()));
    }
    // Timings and counters are aggregate properties; individual answers
    // expose only their move, score, depth and guarantee.
    double duration=elapsed(start);
    std::ostringstream s;
    s<<"{\"count\":"<<boards.size()<<",\"ms\":"<<std::fixed<<std::setprecision(3)<<duration
     <<",\"backend\":\""<<((e.cl&&e.calls>c0)?e.device:"cpu")<<"\",\"model\":\""<<e.eval.name
     <<"\",\"dispatches\":"<<(e.calls-c0)<<",\"lanes\":"<<(e.lanes-n0)
     <<profile_json(e,g0,small0,profile)<<",\"answers\":[";
    for(size_t j=0;j<answers.size();++j){
        if(j)s<<',';
        auto& a=answers[j];
        s<<"{\"move\":\""<<square(a.move)<<"\",\"score\":"<<a.score
         <<",\"depth\":"<<a.depth<<",\"exact\":"<<(a.exact?"true":"false")<<",\"scores\":{";
        for(size_t k=0;k<a.scores.size();k++){
            if(k)s<<',';
            s<<"\""<<square(a.scores[k].first)<<"\":"<<a.scores[k].second;
        }
        s<<"}}";
    }
    s<<"]}";return s.str();
}
} // namespace dgo
