// SPDX-License-Identifier: GPL-3.0-or-later
#include "batch.hpp"
#include <charconv>
#include <cctype>
#include <string_view>
using namespace dgo;
namespace {
std::string_view field(const std::string& s,const char* key){
    auto k=std::string("\"")+key+"\"";auto pos=s.find(k);
    if(pos==std::string::npos)return {};
    pos=s.find_first_not_of(" \r\n\t",pos+k.size());
    if(pos==std::string::npos||s[pos]!=':')throw std::runtime_error("invalid field");
    pos=s.find_first_not_of(" \r\n\t",pos+1);
    if(pos==std::string::npos)throw std::runtime_error("missing value");
    return std::string_view(s).substr(pos);
}
int number(const std::string& s,const char* key,int fallback){
    auto v=field(s,key);if(v.empty())return fallback;
    int n=0;auto r=std::from_chars(v.data(),v.data()+v.size(),n);
    if(r.ec!=std::errc{}||r.ptr==v.data()+v.size()||std::string(" \r\n\t,}").find(*r.ptr)==std::string::npos)
        throw std::runtime_error("invalid number");
    return n;
}
void run(Engine& engine,int tail,int waves,bool profile,int chunk){
    std::string s;Frontier f;f.max_tail=tail;f.wave_count=waves;
    if(chunk)f.mid_chunk=f.exact_chunk=size_t(chunk);
    while(std::getline(std::cin,s)){
        try{
            if(s.size()>65536)throw std::runtime_error("request too long");
            if(field(s,"warmup").substr(0,4)=="true"){
                std::cout<<"{\"ready\":true,\"backend\":\""<<engine.device<<"\",\"model\":\""<<engine.eval.name<<"\"}\n"<<std::flush;
                continue;
            }
            engine.launch_sizes.clear();
            auto batch=field(s,"boards");
            if(!batch.empty()){
                auto boards=read_batch(batch);
                int d=number(s,"depth",0),ms=number(s,"ms",0);
                if(d<0||d>16||ms!=0)throw std::runtime_error("boards require depth in 0..16 and ms=0");
                std::cout<<solve_batch_json(engine,f,boards,d,profile)<<"\n"<<std::flush;
                continue;
            }
            auto b=field(s,"board");
            if(b.size()<66||b.front()!='"')throw std::runtime_error("missing board");
            auto end=b.find('"',1);
            if(end==std::string_view::npos)throw std::runtime_error("unterminated board");
            Pos pos=parse(std::string(b.substr(1,end-1)));
            int depth=number(s,"depth",0);
            int ms=number(s,"ms",depth||!engine.eval.nf?0:150);
            if(ms<0||ms>60000||depth<0||depth>60)throw std::runtime_error("ms/depth out of range");
            auto start=Clock::now();uint64_t old=engine.calls,oldn=engine.lanes;
            double g0=engine.gpu_ms;uint64_t c0=engine.cpu_lanes;
            auto a=analyze(engine,pos,ms,depth,f);
            auto result=encode(a,elapsed(start),engine,engine.calls-old,engine.lanes-oldn);
            if(profile||engine.cpu_lanes>c0){
                result.pop_back();result+=profile_json(engine,g0,c0,profile)+"}";
            }
            std::cout<<result<<"\n";
        }catch(const Stopped&){
            std::cout<<"{\"error\":\"timeout or frontier limit\",\"exact\":false}\n";
        }catch(const std::exception& ex){
            std::cerr<<ex.what()<<"\n";
            std::cout<<"{\"error\":\"invalid input or backend failure\",\"exact\":false}\n";
        }
        std::cout<<std::flush;
    }
}
}
int main(int argc,char** argv){
    try {
        std::string mode="auto",file;
        int index=0,tail=6,waves=-1,count=512,small=0,chunk=0;bool test=false,profile=false;
        for(int i=1;i<argc;i++){
            std::string a=argv[i];
            auto param=[&]()->std::string{if(i+1>=argc)throw std::runtime_error("missing argument");return argv[++i];};
            if(a=="--device")mode=param();
            else if(a=="--index")index=std::stoi(param());
            else if(a=="--eval")file=param();
            else if(a=="--selftest")test=true;
            else if(a=="--count")count=std::stoi(param());
            else if(a=="--tail")tail=std::stoi(param());
            else if(a=="--waves")waves=std::stoi(param());
            else if(a=="--profile")profile=true;
            else if(a=="--cpu-small")small=std::stoi(param());
            else if(a=="--chunk")chunk=std::stoi(param());
            else if(a=="--help"){
                std::cout<<"deepgpu [--device auto|gpu|opencl-cpu|cpu] [--index 0] [--eval eval.dat|eval.raw] [--selftest] [--count 512] [--tail 6] [--waves -1] [--cpu-small 0] [--chunk 0] [--profile]\n";
                return 0;
            }else throw std::runtime_error("unknown option "+a);
        }
        if(chunk<0||chunk>262144||small<0||small>4096||waves<-1||waves>9||tail<1||tail>6||count<1||count>16384||index<0)throw std::runtime_error("argument out of range");
        Engine engine;engine.init(mode,index,file);
        if(test){engine.verify(unsigned(count),true);return 0;}
        if(engine.cl)engine.verify(12,false);
        engine.cpu_small=size_t(small);run(engine,tail,waves,profile,chunk);
        return 0;
    }catch(const std::exception& ex){std::cerr<<ex.what()<<"\n";return 2;}
}
