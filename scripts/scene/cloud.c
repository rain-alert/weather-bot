// עננים נפחיים: צפיפות מרעש Perlin-Worley, ותאורה בצעדים לכיוון השמש. הפלט: בהירות ושקיפות, והצבע נקבע באתר לפי השעה
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <string.h>
#include <stdint.h>
#define N 128
#define M 64
static float base[N*N*N], det[M*M*M];
static inline float cl(float x,float a,float b){return x<a?a:x>b?b:x;}
static inline float ss(float a,float b,float x){x=cl((x-a)/(b-a),0,1);return x*x*(3-2*x);}
static inline uint32_t h3(int x,int y,int z,uint32_t s){uint32_t h=x*374761393u+y*668265263u+z*2147483647u*3u+s*1274126177u;h=(h^(h>>13))*1274126177u;h^=h>>16;h*=2246822519u;return h^(h>>13);}
static float worley(float x,float y,float z,int p,uint32_t s){ // מחזורי
  x*=p;y*=p;z*=p;int ix=floorf(x),iy=floorf(y),iz=floorf(z);float d=9;
  for(int a=-1;a<2;a++)for(int b=-1;b<2;b++)for(int c=-1;c<2;c++){int X=ix+a,Y=iy+b,Z=iz+c;uint32_t h=h3((X%p+p)%p,(Y%p+p)%p,(Z%p+p)%p,s);
    float fx=X+(h&1023)/1023.f-x,fy=Y+((h>>10)&1023)/1023.f-y,fz=Z+((h>>20)&1023)/1023.f-z,q=fx*fx+fy*fy+fz*fz;if(q<d)d=q;}
  return 1-cl(sqrtf(d),0,1);}
static float grad(uint32_t h,float x,float y,float z){static const float G[12][3]={{1,1,0},{-1,1,0},{1,-1,0},{-1,-1,0},{1,0,1},{-1,0,1},{1,0,-1},{-1,0,-1},{0,1,1},{0,-1,1},{0,1,-1},{0,-1,-1}};h%=12;return G[h][0]*x+G[h][1]*y+G[h][2]*z;}
static float perlin(float x,float y,float z,int p,uint32_t s){x*=p;y*=p;z*=p;int ix=floorf(x),iy=floorf(y),iz=floorf(z);float fx=x-ix,fy=y-iy,fz=z-iz,u=fx*fx*fx*(fx*(fx*6-15)+10),v=fy*fy*fy*(fy*(fy*6-15)+10),w=fz*fz*fz*(fz*(fz*6-15)+10),r=0;
  for(int a=0;a<2;a++)for(int b=0;b<2;b++)for(int c=0;c<2;c++)r+=grad(h3((ix+a)%p,(iy+b)%p,(iz+c)%p,s),fx-a,fy-b,fz-c)*(a?u:1-u)*(b?v:1-v)*(c?w:1-w);return r;}
static float smp(const float*t,int n,float x,float y,float z){x=(x-floorf(x))*n;y=(y-floorf(y))*n;z=(z-floorf(z))*n;int a=(int)x%n,b=(int)y%n,c=(int)z%n;float u=x-floorf(x),v=y-floorf(y),w=z-floorf(z);int A=(a+1)%n,B=(b+1)%n,C=(c+1)%n;
#define T(i,j,k) t[((k)*n+(j))*n+(i)]
  return ((T(a,b,c)*(1-u)+T(A,b,c)*u)*(1-v)+(T(a,B,c)*(1-u)+T(A,B,c)*u)*v)*(1-w)+((T(a,b,C)*(1-u)+T(A,b,C)*u)*(1-v)+(T(a,B,C)*(1-u)+T(A,B,C)*u)*v)*w;}
static struct{float x,y,z,r,q;}P[400];static int np;static int mode;static float WX,HZ,soft=.16f,off;
static float density(float x,float y,float z){
  float s=0;
  if(mode==1){ // גוש אחד
    for(int i=0;i<np;i++){float dx=(x-P[i].x),dy=(y-P[i].y),dz=(z-P[i].z)*P[i].q,d=1-sqrtf(dx*dx+dy*dy+dz*dz)/P[i].r;if(d>s)s=d;}
    if(s<=0)return 0; s=ss(0,.55f,s);
    float fl=ss(.0f,.09f,z-.13f); s*=fl;
  }else{ // שכבה רצופה
    float e=smp(base,N,x*.11f+off,y*.11f,.3f); s=ss(.05f,.3f,z)*(1-ss(.45f+.4f*e,.75f+.45f*e,z)); s*=.55f+.7f*e;
  }
  if(s<=0)return 0;
  float b=smp(base,N,x*.9f+off,y*.9f,z*.9f), d=cl((s-(1-b)*1.15f)/(1-(1-b)*.8f),0,1); if(d<=0)return 0;
  float w=smp(det,M,x*2.6f+off,y*2.6f,z*2.6f), w2=smp(det,M,x*6.7f,y*6.7f+off,z*6.7f), w3=smp(det,M,x*15.f,y*15.f+off,z*15.f), er=(w*.55f+w2*.3f+w3*.15f); d=cl((d-(1-er)*.42f)/(1-(1-er)*.42f),0,1); d=cl(d*2.2f,0,1);
  return d;}
int main(int c,char**v){ // cloud mode seed W H out  [cx cz rx rz n]...
  mode=atoi(v[1]);uint32_t sd=atoi(v[2]);int W=atoi(v[3]),H=atoi(v[4]);off=(sd%97)*.137f;srand(sd);
  #pragma omp parallel for
  for(int k=0;k<N;k++)for(int j=0;j<N;j++)for(int i=0;i<N;i++){float x=(i+.5f)/N,y=(j+.5f)/N,z=(k+.5f)/N,p=0,a=.55f;int q=4;for(int o=0;o<5;o++){p+=a*perlin(x,y,z,q,7+o);a*=.52f;q*=2;}p=cl(p*.9f+.5f,0,1);
    float wo=worley(x,y,z,5,3)*.6f+worley(x,y,z,10,4)*.28f+worley(x,y,z,20,5)*.12f;base[(k*N+j)*N+i]=cl(wo+(p-.5f)*.55f,0,1);}
  #pragma omp parallel for
  for(int k=0;k<M;k++)for(int j=0;j<M;j++)for(int i=0;i<M;i++){float x=(i+.5f)/M,y=(j+.5f)/M,z=(k+.5f)/M;det[(k*M+j)*M+i]=worley(x,y,z,4,11)*.6f+worley(x,y,z,8,12)*.28f+worley(x,y,z,16,13)*.12f;}
  float asp=(float)W/H;WX=asp;HZ=1;
  if(mode==1){for(int i=6;i+4<c;i+=5){float cx=atof(v[i]),cz=atof(v[i+1]),rx=atof(v[i+2]),rz=atof(v[i+3]);int n=atoi(v[i+4]);for(int k=0;k<n&&np<400;k++){float a=(rand()%1000)/1000.f*2-1,b=(rand()%1000)/1000.f,e=(rand()%1000)/1000.f*2-1,m=1-a*a*.75f;P[np].x=cx+a*rx;P[np].z=cz+b*rz*m;P[np].y=.5f+e*.34f;P[np].r=(.16f+.17f*((rand()%1000)/1000.f))*(.65f+.5f*m)*(rz/.35f);P[np].q=1.12f;np++;}}}
  unsigned char*o=malloc(W*H*2);float L[3]={-.52f,-.42f,.74f};
  #pragma omp parallel for schedule(dynamic,8)
  for(int j=0;j<H;j++)for(int i=0;i<W;i++){float x=(i+.5f)/W*asp,z=1-(j+.5f)/H,T=1,I=0,J=((h3(i,j,0,1)&1023)/1023.f);int S=mode==1?96:80;float dy=1.3f/S;
    for(int k=0;k<S&&T>.01f;k++){float y=-.15f+(k+J)*dy,zz=z+(mode==1?0:y*.16f),d=density(x,y,zz);if(d<=0)continue;
      float ta=0,st=.028f,t=0;for(int q=0;q<7;q++){t+=st;ta+=density(x+L[0]*t,y+L[1]*t,zz+L[2]*t)*st;st*=1.42f;}
      float sg=mode==1?26:20,tau=ta*sg,sun=.72f*expf(-tau)+.22f*expf(-tau*.32f)+.06f*expf(-tau*.1f),pw=1-expf(-d*5.5f),am=.10f+.34f*ss(.12f,.85f,zz),li=sun*(.35f+.65f*pw)*.92f+am,a=1-expf(-d*sg*dy);
      I+=T*a*li;T*=1-a;}
    float al=1-T;o[(j*W+i)*2]=(unsigned char)(cl(al>.002f?I/al:0,0,1)*255+.5f);o[(j*W+i)*2+1]=(unsigned char)(cl(al*1.02f,0,1)*255+.5f);}
  FILE*f=fopen(v[5],"wb");fwrite(o,1,W*H*2,f);fclose(f);return 0;}
