// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "cl_runtime.hpp"
#include "eval.hpp"
#include <chrono>
#include <iostream>
#include <memory>
#include <random>
#include <cstdlib>
#include <limits>

namespace dgo {
using Clock=std::chrono::steady_clock;
inline double elapsed(Clock::time_point start){return std::chrono::duration<double,std::milli>(Clock::now()-start).count();}
inline U low(U v){return v&(0-v);}
constexpr U corners=UINT64_C(0x8100000000000081),danger=UINT64_C(0x42c300000000c342);
inline Pos swap(Pos x){return {x.o,x.p};}
inline U pick(U m){return low((m&corners)?(m&corners):(m&~danger)?m&~danger:m);}
template<int D> inline U shift(U b){
    if constexpr(D>0)return b<<D;else return b>>(-D);
}
template<int D,bool Flip>
inline U ray(U src,U opp,U own) {
    U mask=(D==8||D==-8)?opp:opp&UINT64_C(0x7e7e7e7e7e7e7e7e);
    U x=shift<D>(src)&mask;
    for(int i=0;i<5;i++)x|=shift<D>(x)&mask;
    if constexpr(Flip)return shift<D>(x)&own?x:0;
    else return shift<D>(x);
}
template<bool Flip>
inline U all(U src,U o,U p){
    return ray<1,Flip>(src,o,p)|ray<-1,Flip>(src,o,p)
        |ray<8,Flip>(src,o,p)|ray<-8,Flip>(src,o,p)
        |ray<7,Flip>(src,o,p)|ray<-7,Flip>(src,o,p)
        |ray<9,Flip>(src,o,p)|ray<-9,Flip>(src,o,p);
}
inline U legal(Pos b){return all<false>(b.p,b.o,b.p)&~(b.p|b.o);}
inline Pos play(Pos b,U bit){U f=all<true>(bit,b.o,b.p);return {b.o^f,b.p|f|bit};}
inline std::string square(int x){
    if(x==64)return "PS";
    if(x==65)return "--";
    return {char('A'+x%8),char('1'+x/8)};
}
inline Pos parse(std::string s){
    if(s.size()<64 || s.size()>66)throw std::runtime_error("invalid OBF board");
    Pos b{0,0};
    for (int j=0;j<64;j++) {
        switch(s[j]){
        case 'X':case 'x':case '*':case 'b':case 'B':b.p|=U(1)<<j;break;
        case 'O':case 'o':case 'w':case 'W':b.o|=U(1)<<j;break;
        case '-':case '.':break;
        default:throw std::runtime_error("invalid board square");
        }
    }
    if(s.size()==64)return b;
    if(s.size()==66&&s[64]!=' ')throw std::runtime_error("invalid OBF separator");
    char c=s.back();
    if(c=='O'||c=='o'||c=='W'||c=='w')return swap(b);
    if(c=='X'||c=='x'||c=='B'||c=='b'||c=='*')return b;
    throw std::runtime_error("invalid side");
}
inline std::string show(Pos b){
    std::string s(64,'-');
    for(int i=0;i<64;i++)s[i]=(b.p>>i)&1?'X':(b.o>>i)&1?'O':'-';
    return s+" X";
}
struct Stopped {};
struct Timeout {
    Clock::time_point stop=Clock::time_point::max();
    unsigned nodes=0;
    void check()const {if(Clock::now()>=stop)throw Stopped{};}
    void tick(){if((++nodes&255)==0)check();}
};
inline int reference(Pos b,int d,const Eval& e,int a=-65,int beta=65,Timeout* t=nullptr){
    if(t)t->tick();
    U m=legal(b);
    if(!m){
        if(!legal(swap(b)))return finalscore(b);
        if(!d)return e.score(b);
        return -reference(swap(b),d,e,-beta,-a,t);
    }
    if(!d)return e.score(b);
    int best=-65;
    while(m){
        U x=pick(m);m^=x;
        int v=-reference(play(b,x),d-1,e,-beta,-a,t);
        best=std::max(best,v);
        a=std::max(a,v);
        if(a>=beta)break;
    }
    return best;
}
inline Pos random_position(std::mt19937_64& rng,int target){
    for(;;){
        Pos b{UINT64_C(0x0000000810000000),UINT64_C(0x0000001008000000)};
        while(empty(b)>target){
            U moves=legal(b);
            if(!moves){
                b=swap(b);moves=legal(b);
                if(!moves)break;
            }
            int k=int(rng()%cnt(moves));
            for(int i=0;i<k;i++)moves&=moves-1;
            b=play(b,low(moves));
        }
        if(empty(b)==target)return b;
    }
}
struct Engine{
    Eval eval;
    std::unique_ptr<Driver> cl;
    std::string device="cpu";
    bool strict=false;
    uint64_t calls=0,lanes=0;
    double gpu_ms=0;
    // OpenCL wall time includes host dispatch, wait and device I/O.
    size_t cpu_small=0;
    uint64_t cpu_lanes=0;
    std::vector<size_t> launch_sizes;
    void init(const std::string& mode,int index,const std::string& file){
        eval.load(file);
        if(mode=="cpu")return;
        strict=mode!="auto";
        if(mode!="auto"&&mode!="gpu"&&mode!="opencl-cpu")throw std::runtime_error("unknown device");
        try{
            cl=std::make_unique<Driver>();
            cl->open(mode=="opencl-cpu",index,eval.kernel_source(),eval.weights);
            device=mode=="opencl-cpu"?"opencl-cpu":"gpu";
            std::cerr<<"OpenCL: "<<cl->vendor<<" / "<<cl->name<<" / "<<cl->units<<" units\n";
        }catch(const std::exception& ex){
            if(strict)throw;
            disable(ex.what());
        }
    }
    void disable(const std::string& why){
        std::cerr<<"Using native CPU fallback: "<<why<<"\n";
        cl.reset();device="cpu";
    }
    std::vector<Lane> full;
    void run(const Pos* in,int32_t* out,size_t n,int d,Timeout* t=nullptr){
        full.resize(n);
        for(size_t i=0;i<n;i++)full[i]={in[i].p,in[i].o,-65,65};
        runLanes(full.data(),out,n,d,t);
    }
    void runLanes(const Lane* in,int32_t* out,size_t n,int d,Timeout* t=nullptr){
        if(d<0||d>6)throw std::runtime_error("lane depth outside 0..6");
        if(!n)return;
        for(size_t i=0;i<n;i++) {
            if(in[i].p&in[i].o)throw std::runtime_error("overlap");
            if(empty(Pos{in[i].p,in[i].o})>d&&!eval.nf)throw std::runtime_error("eval.dat or eval.raw required for nonterminal search");
        }
        if(t)t->check();
        // Explicit option for tiny waves in production, never enabled in
        // the device self-test. Timed responses report any CPU assistance.
        if(t && cpu_small && cl && n<=cpu_small){
            cpu_lanes+=n;
            for(size_t i=0;i<n;++i)
                out[i]=reference({in[i].p,in[i].o},d,eval,in[i].a,in[i].b,t);
            return;
        }
        if(cl)try{
            auto start=Clock::now();
            cl->run(in,out,n,d);
            ++calls;lanes+=n;gpu_ms+=elapsed(start);
            if(t)launch_sizes.push_back(n);
            for(size_t i=0;i<n;i++)if(out[i]<-64||out[i]>64)throw std::runtime_error("invalid kernel output");
            return;
        }catch(const std::exception& ex){
            if(strict)throw;
            disable(ex.what());
        }
        for(size_t i=0;i<n;i++)out[i]=reference({in[i].p,in[i].o},d,eval,in[i].a,in[i].b,t);
    }
    // A device that returns even one wrong adversarial score is never used
    // automatically; strict GPU mode rejects the whole command.
    void verify(unsigned count,bool verbose){
        std::mt19937_64 rng(450230179);
        size_t checked=0;
        for(int depth=0;depth<=6;++depth){
            std::vector<Pos> in;
            for(unsigned j=0;j<count;j++)in.push_back(random_position(rng,depth));
            in.push_back({0,~U(0)});
            in.push_back({~U(0),0});
            if(eval.nf && depth<=2)for(unsigned j=0;j<count*2;j++)in.push_back(random_position(rng,5+int(rng()%56)));
            std::vector<int32_t> out(in.size());
            run(in.data(),out.data(),in.size(),depth);
            int passes=0;
            for(size_t i=0;i<in.size();i++){
                int expected=reference(in[i],depth,eval);
                if(!legal(in[i])&&legal(swap(in[i])))++passes;
                if(expected!=out[i]){
                    std::string err="kernel mismatch: "+show(in[i])+" d="+std::to_string(depth)+
                        " expected="+std::to_string(expected)+" got="+std::to_string(out[i]);
                    if(strict||verbose)throw std::runtime_error(err);
                    disable(err);return;
                }
            }
            if(verbose)std::cerr<<"d="<<depth<<" checked="<<in.size()<<" passes="<<passes<<"\n";
            checked+=in.size();
            // Check fail-soft bounds as well as full-window answers. A lower
            // or upper bound must never claim more than the exact score.
            if(depth>=2){
                std::vector<Lane> narrow;
                for(size_t i=0;i<in.size();i++) {
                    int alpha=std::clamp(int(out[i])+int(i%11)-5,-65,64);
                    int beta=std::min(65,alpha+1+int(i%3));
                    narrow.push_back({in[i].p,in[i].o,alpha,beta});
                }
                std::vector<int32_t> trial(in.size());
                runLanes(narrow.data(),trial.data(),trial.size(),depth);
                for(size_t i=0;i<in.size();i++) {
                    int v=out[i],a=narrow[i].a,b=narrow[i].b,h=trial[i];
                    bool ok=(v<=a)?v<=h&&h<=a:(v>=b)?b<=h&&h<=v:v==h;
                    if(!ok){
                        if(strict||verbose)throw std::runtime_error("kernel window violation: "+show(in[i]));
                        disable("kernel window mismatch");return;
                    }
                }
                checked+=in.size();
            }
        }
        if(verbose)std::cout<<"{\"status\":\"ok\",\"backend\":\""<<device<<"\",\"model\":\""<<eval.name<<"\",\"checked\":"<<checked<<",\"dispatches\":"<<calls<<",\"kernel_and_io_ms\":"<<gpu_ms<<"}\n";
    }
};
} // dgo
