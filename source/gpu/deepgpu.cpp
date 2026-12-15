// SPDX-License-Identifier: GPL-3.0-or-later
#include "analysis.hpp"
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
void run(Engine& engine,int tail,int waves){
    std::string s;Frontier f;f.max_tail=tail;f.wave_count=waves;
    while(std::getline(std::cin,s)){
        try{
            if(s.size()>8192)throw std::runtime_error("request too long");
            if(field(s,"warmup").substr(0,4)=="true"){
                std::cout<<"{\"ready\":true,\"backend\":\""<<engine.device<<"\",\"model\":\""<<engine.eval.name<<"\"}\n"<<std::flush;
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
            auto a=analyze(engine,pos,ms,depth,f);
            std::cout<<encode(a,elapsed(start),engine,engine.calls-old,engine.lanes-oldn)<<"\n";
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
        int index=0,tail=6,waves=5,count=512;bool test=false;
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
            else if(a=="--help"){
                std::cout<<"deepgpu [--device auto|gpu|opencl-cpu|cpu] [--index 0] [--eval eval.dat|eval.raw] [--selftest] [--count 512] [--tail 6] [--waves 5]\n";
                return 0;
            }else throw std::runtime_error("unknown option "+a);
        }
        if(waves<0||waves>9||tail<1||tail>6||count<1||count>16384||index<0)throw std::runtime_error("argument out of range");
        Engine engine;engine.init(mode,index,file);
        if(test){engine.verify(unsigned(count),true);return 0;}
        if(engine.cl)engine.verify(12,false);
        run(engine,tail,waves);
        return 0;
    }catch(const std::exception& ex){std::cerr<<ex.what()<<"\n";return 2;}
}
