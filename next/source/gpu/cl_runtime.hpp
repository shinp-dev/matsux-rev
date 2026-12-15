// SPDX-License-Identifier: GPL-3.0-or-later
// Only the ABI of OpenCL 1.2 is required: build without proprietary SDKs.
#pragma once
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>
#include <utility>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#define CLABI __stdcall
#else
#include <dlfcn.h>
#define CLABI
#endif

namespace dgo {
struct Lane {uint64_t p,o; int32_t a,b;};
static_assert(sizeof(Lane)==24);
struct Driver {
    using ptr = void*;
    using i32 = int32_t;
    using u32 = uint32_t;
    using u64 = uint64_t;
    using Notify = void (CLABI *)(const char*,const void*,size_t,void*);
    using Built = void (CLABI *)(void*,void*);
#ifdef _WIN32
    HMODULE dll = nullptr;
#else
    ptr dll = nullptr;
#endif
    ptr ctx=nullptr, q=nullptr, prog=nullptr, kernel=nullptr, dev=nullptr;
    ptr weights=nullptr, in=nullptr, out=nullptr;
    size_t capacity=0;
    std::string name, vendor;
    u32 units=0;
#define IMPORT(R,F,...) using F##T = R (CLABI *)(__VA_ARGS__); F##T F=nullptr
    IMPORT(i32,clGetPlatformIDs,u32,ptr*,u32*);
    IMPORT(i32,clGetDeviceIDs,ptr,u64,u32,ptr*,u32*);
    IMPORT(i32,clGetDeviceInfo,ptr,u32,size_t,ptr,size_t*);
    IMPORT(ptr,clCreateContext,const intptr_t*,u32,const ptr*,Notify,ptr,i32*);
    IMPORT(ptr,clCreateCommandQueue,ptr,ptr,u64,i32*);
    IMPORT(ptr,clCreateProgramWithSource,ptr,u32,const char**,const size_t*,i32*);
    IMPORT(i32,clBuildProgram,ptr,u32,const ptr*,const char*,Built,ptr);
    IMPORT(i32,clGetProgramBuildInfo,ptr,ptr,u32,size_t,ptr,size_t*);
    IMPORT(ptr,clCreateKernel,ptr,const char*,i32*);
    IMPORT(ptr,clCreateBuffer,ptr,u64,size_t,ptr,i32*);
    IMPORT(i32,clSetKernelArg,ptr,u32,size_t,const void*);
    IMPORT(i32,clEnqueueWriteBuffer,ptr,ptr,u32,size_t,size_t,const void*,u32,const ptr*,ptr*);
    IMPORT(i32,clEnqueueReadBuffer,ptr,ptr,u32,size_t,size_t,ptr,u32,const ptr*,ptr*);
    IMPORT(i32,clEnqueueNDRangeKernel,ptr,ptr,u32,const size_t*,const size_t*,const size_t*,u32,const ptr*,ptr*);
    IMPORT(i32,clReleaseMemObject,ptr);
    IMPORT(i32,clReleaseContext,ptr);
    IMPORT(i32,clReleaseCommandQueue,ptr);
    IMPORT(i32,clReleaseProgram,ptr);
    IMPORT(i32,clReleaseKernel,ptr);
#undef IMPORT
    Driver()=default;
    Driver(const Driver&)=delete;
    Driver& operator=(const Driver&)=delete;
    ~Driver(){
        if (kernel) clReleaseKernel(kernel);
        if (weights) clReleaseMemObject(weights);
        if (in) clReleaseMemObject(in);
        if (out) clReleaseMemObject(out);
        if (prog) clReleaseProgram(prog);
        if (q) clReleaseCommandQueue(q);
        if (ctx) clReleaseContext(ctx);
#ifdef _WIN32
        if(dll) FreeLibrary(dll);
#else
        if(dll) dlclose(dll);
#endif
    }
    static void ok(int err,const char* what){
        if(err) throw std::runtime_error(std::string(what)+" failed, OpenCL "+std::to_string(err));
    }
    void load() {
#ifdef _WIN32
        // Never search the working directory for a DLL.
        dll=LoadLibraryExW(L"OpenCL.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
#define GET(F) F = reinterpret_cast<F##T>(GetProcAddress(dll,#F)); if(!F) throw std::runtime_error("Missing " #F)
#else
        dll=dlopen("libOpenCL.so.1",RTLD_NOW|RTLD_LOCAL);
#define GET(F) F = reinterpret_cast<F##T>(dlsym(dll,#F)); if(!F) throw std::runtime_error("Missing " #F)
#endif
        if(!dll) throw std::runtime_error("OpenCL loader not found");
        GET(clGetPlatformIDs); GET(clGetDeviceIDs); GET(clGetDeviceInfo); GET(clCreateContext);
        GET(clCreateCommandQueue); GET(clCreateProgramWithSource); GET(clBuildProgram);
        GET(clGetProgramBuildInfo); GET(clCreateKernel); GET(clCreateBuffer);
        GET(clSetKernelArg); GET(clEnqueueWriteBuffer); GET(clEnqueueReadBuffer);
        GET(clEnqueueNDRangeKernel); GET(clReleaseMemObject); GET(clReleaseContext);
        GET(clReleaseCommandQueue); GET(clReleaseProgram); GET(clReleaseKernel);
#undef GET
    }
    std::string info(ptr device,u32 selector){
        size_t n=0;
        ok(clGetDeviceInfo(device,selector,0,nullptr,&n),"device info");
        std::vector<char> buf(n+1,0);
        ok(clGetDeviceInfo(device,selector,n,buf.data(),nullptr),"device info");
        return buf.data();
    }
    std::vector<ptr> devices(bool cpu){
        u32 count=0; std::vector<ptr> ret;
        int e=clGetPlatformIDs(0,nullptr,&count);
        if (e==-1001 || !count) return ret;
        ok(e,"platform count");
        std::vector<ptr> platforms(count);
        ok(clGetPlatformIDs(count,platforms.data(),nullptr),"platform list");
        for (auto platform:platforms){
            u32 n=0; u64 requested=cpu?2u:4u;
            if(clGetDeviceIDs(platform,requested,0,nullptr,&n)!=0 || !n) continue;
            std::vector<ptr> ds(n);
            ok(clGetDeviceIDs(platform,requested,n,ds.data(),nullptr),"device list");
            for(auto d:ds){
                u32 little=0,available=0,compiler=0;
                if(clGetDeviceInfo(d,0x1026,4,&little,nullptr)||!little)continue;
                if(clGetDeviceInfo(d,0x1027,4,&available,nullptr)||!available)continue;
                if(clGetDeviceInfo(d,0x1028,4,&compiler,nullptr)||!compiler)continue;
                ret.push_back(d);
            }
        }
        return ret;
    }
    ptr buf(u64 flags,size_t bytes,ptr src=nullptr){
        i32 e=0; ptr b=clCreateBuffer(ctx,flags,bytes,src,&e); ok(e,"clCreateBuffer"); return b;
    }
    void open(bool cpu,int index,const std::string& src,const std::vector<int16_t>& w){
        load(); auto ds=devices(cpu);
        if(index<0||size_t(index)>=ds.size()) throw std::runtime_error(cpu?"OpenCL CPU not found":"OpenCL GPU not found");
        dev=ds[index]; name=info(dev,0x102b); vendor=info(dev,0x102c);
        ok(clGetDeviceInfo(dev,0x1002,sizeof(units),&units,nullptr),"device units");
        i32 e=0;
        ctx=clCreateContext(nullptr,1,&dev,nullptr,nullptr,&e);ok(e,"clCreateContext");
        q=clCreateCommandQueue(ctx,dev,0,&e);ok(e,"clCreateCommandQueue");
        const char* code=src.c_str(); const size_t n=src.size();
        prog=clCreateProgramWithSource(ctx,1,&code,&n,&e);ok(e,"clCreateProgramWithSource");
        e=clBuildProgram(prog,1,&dev,"-cl-std=CL1.2",nullptr,nullptr);
        if(e){
            size_t size=0; clGetProgramBuildInfo(prog,dev,0x1183,0,nullptr,&size);
            std::vector<char> log(size+1,0); clGetProgramBuildInfo(prog,dev,0x1183,size,log.data(),nullptr);
            throw std::runtime_error("OpenCL compilation failed: "+std::string(log.data()));
        }
        kernel=clCreateKernel(prog,"solve_batch",&e);ok(e,"clCreateKernel");
        int16_t dummy=0; weights=buf(4u|32u,w.empty()?2:w.size()*2,w.empty()?&dummy:const_cast<int16_t*>(w.data()));
        ok(clSetKernelArg(kernel,2,sizeof(weights),&weights),"weight arg");
    }
    // The caller owns positions and scores throughout each blocking transfer.
    void run(const void* positions,int32_t* scores,size_t count,int32_t depth){
        if(!count)return;
        if(count>capacity) {
            if(in){clReleaseMemObject(in);in=nullptr;}
            if(out){clReleaseMemObject(out);out=nullptr;}
            capacity=0;
            in=buf(4u,count*sizeof(Lane)); out=buf(2u,count*4);
            ok(clSetKernelArg(kernel,0,sizeof(in),&in),"input arg");
            ok(clSetKernelArg(kernel,1,sizeof(out),&out),"output arg");
            capacity=count;
        }
        ok(clSetKernelArg(kernel,3,sizeof(depth),&depth),"depth arg");
        ok(clEnqueueWriteBuffer(q,in,1,0,count*sizeof(Lane),positions,0,nullptr,nullptr),"write");
        ok(clEnqueueNDRangeKernel(q,kernel,1,nullptr,&count,nullptr,0,nullptr,nullptr),"dispatch");
        ok(clEnqueueReadBuffer(q,out,1,0,count*4,scores,0,nullptr,nullptr),"read");
    }
};
} // namespace dgo
#undef CLABI
