#include <stdio.h>
#include <time.h>
int check(const char*,const char*,const char*,const char*,const char*);
int main(int c,char**v){ struct timespec a,b; clock_gettime(CLOCK_MONOTONIC,&a); int r=check(v[1],v[2],v[3],v[4],v[5]); clock_gettime(CLOCK_MONOTONIC,&b); printf("%s in %.1f ms\n", r?"REFUSED":"OK",(b.tv_sec-a.tv_sec)*1e3+(b.tv_nsec-a.tv_nsec)/1e6); return r; }
