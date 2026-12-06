#define _GNU_SOURCE
#include <dlfcn.h>
#include <jni.h>
#include <limits.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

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

static void *run(void *arg) {
    (void)arg;
    const char *root=getenv("BPACK_ROOT");
    char home[PATH_MAX], library[PATH_MAX], glue[PATH_MAX], one[PATH_MAX], two[PATH_MAX];
    JavaVM *vm=NULL;
    JNIEnv *env=NULL;
    jclass klass=NULL;
    jmethodID open_id=NULL, probe_id=NULL, close_id=NULL;
    int opened=0;
    if (!root || build_path(home,root,"jvm") || build_path(library,home,"lib/server/libjvm.so") ||
        build_path(glue,root,"glue") || build_path(one,root,"jars/commons-lang3-3.1.jar") ||
        build_path(two,root,"jars/commons-lang3-3.2.jar")) goto initialized;
    char classpath[PATH_MAX+32], javahome[PATH_MAX+32];
    snprintf(classpath,sizeof classpath,"-Djava.class.path=%s",glue);
    snprintf(javahome,sizeof javahome,"-Djava.home=%s",home);
    void *handle=dlopen(library,RTLD_NOW|RTLD_LOCAL);
    if (!handle) { fprintf(stderr,"JVM load: %s\n",dlerror()); goto initialized; }
    create_jvm_fn create=(create_jvm_fn)dlsym(handle,"JNI_CreateJavaVM");
    if (!create) goto initialized;
    JavaVMOption options[]={{classpath,NULL},{javahome,NULL},{"-Xrs",NULL}};
    JavaVMInitArgs settings={JNI_VERSION_1_8,3,options,JNI_FALSE};
    if (create(&vm,(void**)&env,&settings)!=JNI_OK) goto initialized;
    klass=(*env)->FindClass(env,"BeeJni");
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
