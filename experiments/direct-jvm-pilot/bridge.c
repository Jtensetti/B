#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <jni.h>
#include <limits.h>
#include <locale.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

typedef jint (*create_jvm_fn)(JavaVM **, void **, void *);
static pthread_t worker;
static pthread_mutex_t caller=PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t lock=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
static int started, ready, request, answer, selected, mask;
static int pending;

static int build_path(char out[PATH_MAX], const char *root, const char *suffix) {
    int length=snprintf(out, PATH_MAX, "%s/%s",root,suffix);
    return length<0 || length>=PATH_MAX;
}

// Define the known bootstrap class from verified Hive bytes. A JVM's
// application classpath can canonicalize /proc paths using its locale.
static jclass define_glue(JNIEnv *env, const char *path) {
    FILE *file=fopen(path,"rb");
    if (!file) return NULL;
    unsigned char data[16384];
    size_t n=fread(data,1,sizeof data,file);
    int ok=!ferror(file) && feof(file) && n>0;
    fclose(file);
    if (!ok) return NULL;
    jclass loader_class=(*env)->FindClass(env,"java/lang/ClassLoader");
    if (!loader_class) return NULL;
    jmethodID getter=(*env)->GetStaticMethodID(env,loader_class,"getSystemClassLoader","()Ljava/lang/ClassLoader;");
    if (!getter) return NULL;
    jobject loader=(*env)->CallStaticObjectMethod(env,loader_class,getter);
    if (!loader || (*env)->ExceptionCheck(env)) return NULL;
    jclass out=(*env)->DefineClass(env,"BeeJni",loader,(const jbyte *)data,(jsize)n);
    (*env)->DeleteLocalRef(env,loader);
    (*env)->DeleteLocalRef(env,loader_class);
    return out;
}

static void *run(void *arg) {
    (void)arg;
    const char *root=getenv("BPACK_ROOT");
    int rootfd=-1;
    locale_t utf8=newlocale(LC_CTYPE_MASK,"C.UTF-8",(locale_t)0);
    locale_t previous=utf8?uselocale(utf8):(locale_t)0;
    char alias[64], home[PATH_MAX], library[PATH_MAX], glue[PATH_MAX], one[PATH_MAX], two[PATH_MAX];
    JavaVM *vm=NULL;
    JNIEnv *env=NULL;
    jclass klass=NULL;
    jmethodID open_id=NULL, probe_id=NULL, close_id=NULL;
    int opened=0;
    // Keep an ASCII alias to the pinned extraction root for both JVM
    // options and JNI strings, even if its real Linux path is not ASCII.
    if (!root || (rootfd=open(root,O_RDONLY|O_DIRECTORY|O_CLOEXEC))<0) goto initialized;
    int alias_size=snprintf(alias,sizeof alias,"/proc/self/fd/%d",rootfd);
    if (alias_size<0 || (size_t)alias_size>=sizeof alias ||
        build_path(home,alias,"jvm") || build_path(library,home,"lib/server/libjvm.so") ||
        build_path(glue,alias,"glue/BeeJni.class") || build_path(one,alias,"jars/commons-lang3-3.1.jar") ||
        build_path(two,alias,"jars/commons-lang3-3.2.jar")) goto initialized;
    char javahome[PATH_MAX+32];
    snprintf(javahome,sizeof javahome,"-Djava.home=%s",home);
    void *handle=dlopen(library,RTLD_NOW|RTLD_LOCAL);
    if (!handle) { fprintf(stderr,"JVM load: %s\n",dlerror()); goto initialized; }
    create_jvm_fn create=(create_jvm_fn)dlsym(handle,"JNI_CreateJavaVM");
    if (!create) goto initialized;
    JavaVMOption options[]={{"-Djava.class.path=",NULL},{javahome,NULL},{"-Xrs",NULL}};
    JavaVMInitArgs settings={JNI_VERSION_1_8,3,options,JNI_FALSE};
    if (create(&vm,(void**)&env,&settings)!=JNI_OK) goto initialized;
    klass=define_glue(env,glue);
    if (!klass) goto initialized;
    open_id=(*env)->GetStaticMethodID(env,klass,"open","(Ljava/lang/String;Ljava/lang/String;)V");
    probe_id=(*env)->GetStaticMethodID(env,klass,"probe","(II)I");
    close_id=(*env)->GetStaticMethodID(env,klass,"close","()V");
    if (!open_id || !probe_id || !close_id) goto initialized;
    jstring old=(*env)->NewStringUTF(env,one), new=(*env)->NewStringUTF(env,two);
    if (!old || !new || (*env)->ExceptionCheck(env)) goto initialized;
    (*env)->CallStaticVoidMethod(env,klass,open_id,old,new);
    (*env)->DeleteLocalRef(env,old);
    (*env)->DeleteLocalRef(env,new);
    opened=!(*env)->ExceptionCheck(env);
initialized:
    int ok=opened;
    if (env && (*env)->ExceptionCheck(env)) (*env)->ExceptionDescribe(env);
    pthread_mutex_lock(&lock);
    ready=ok?1:-1;
    pthread_cond_broadcast(&cv);
    if (!ok) {
        pthread_mutex_unlock(&lock);
        if (vm) (*vm)->DestroyJavaVM(vm);
        if (rootfd>=0) close(rootfd);
        if (previous) uselocale(previous);
        if (utf8) freelocale(utf8);
        return NULL;
    }
    for (;;) {
        while (!pending) pthread_cond_wait(&cv,&lock);
        int operation=request, a=selected, b=mask;
        pthread_mutex_unlock(&lock);
        int result=0;
        if (operation==1)
            result=(*env)->CallStaticIntMethod(env,klass,probe_id,(jint)a,(jint)b);
        else
            (*env)->CallStaticVoidMethod(env,klass,close_id);
        if ((*env)->ExceptionCheck(env)) { (*env)->ExceptionDescribe(env); result=-1; }
        if (operation==2 && (*vm)->DestroyJavaVM(vm)!=JNI_OK) result=-1;
        pthread_mutex_lock(&lock);
        answer=result;
        pending=0;
        pthread_cond_broadcast(&cv);
        if (operation==2) break;
    }
    pthread_mutex_unlock(&lock);
    close(rootfd);
    if (previous) uselocale(previous);
    if (utf8) freelocale(utf8);
    return NULL;
}

static int call(int operation,int a,int b) {
    pthread_mutex_lock(&lock);
    if (!started) {
        if (operation!=1 || pthread_create(&worker,NULL,run,NULL)!=0) {
            pthread_mutex_unlock(&lock);return -1;
        }
        started=1;
    }
    while (!ready) pthread_cond_wait(&cv,&lock);
    if (started!=1 || ready<0 || pending) { pthread_mutex_unlock(&lock);return -1; }
    if (operation==2) started=2;
    request=operation;selected=a;mask=b;pending=1;
    pthread_cond_broadcast(&cv);
    while (pending) pthread_cond_wait(&cv,&lock);
    int result=answer;
    pthread_mutex_unlock(&lock);
    if (operation==2) pthread_join(worker,NULL);
    return result;
}

int64_t jvm_xor(int64_t variant,int64_t bits) {
    if (variant<0 || variant>1 || bits<0 || bits>7) return -1;
    pthread_mutex_lock(&caller);
    int value=call(1,(int)variant,(int)bits);
    pthread_mutex_unlock(&caller);
    return value;
}

int64_t jvm_finish(void) {
    pthread_mutex_lock(&caller);
    int value=call(2,0,0);
    pthread_mutex_unlock(&caller);
    return value;
}
