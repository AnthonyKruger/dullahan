// Disposable key only. No imports, key provisioning, raw TEE access or persisted blobs.
#include <android/hardware/keymaster/4.0/IKeymasterDevice.h>
#include <android/hidl/manager/1.2/BnHwServiceManager.h>
#include <android/hidl/manager/1.2/BpHwServiceManager.h>
#include <hidl/HidlBinderSupport.h>
#include <hwbinder/ProcessState.h>
#include <cstdio>
#include <cstring>
#include <sys/stat.h>
#include <unistd.h>

using namespace android::hardware::keymaster::V4_0;
using android::hardware::hidl_vec;
using Bytes = hidl_vec<uint8_t>;
using Params = hidl_vec<KeyParameter>;

static bool hardwarePolicy(const Params& auth) {
    bool origin=false, ec=false, curve=false, sign=false, digest=false;
    for (const auto& p : auth) {
        switch (p.tag) {
        case Tag::ORIGIN: origin=p.f.origin==KeyOrigin::GENERATED; break;
        case Tag::ALGORITHM: ec=p.f.algorithm==Algorithm::EC; break;
        case Tag::EC_CURVE: curve=p.f.ecCurve==EcCurve::P_256; break;
        case Tag::PURPOSE: sign=p.f.purpose==KeyPurpose::SIGN; break;
        case Tag::DIGEST: digest=p.f.digest==Digest::SHA_2_256; break;
        default: break;
        }
    }
    return origin && ec && curve && sign && digest;
}

static void show(const char* name, const Bytes& data) {
    printf("%s=",name);
    for (uint8_t x : data) printf("%02x",x);
    puts("");
}

static bool trial(IKeymasterDevice& km, const Bytes& blob, const Bytes& challenge,
                  const KeyParameter& digest) {
    Bytes pub, signature;
    auto ex=km.exportKey(KeyFormat::X509,blob,{}, {},[&](ErrorCode code,const Bytes& key) {
        if (code==ErrorCode::OK) pub=key;
    });
    if (!ex.isOk() || pub.size()!=91) return false;
    KeyParameter nonce{},app{};
    nonce.tag=Tag::ATTESTATION_CHALLENGE;
    nonce.blob=challenge;
    app.tag=Tag::ATTESTATION_APPLICATION_ID;
    // DER sequence of two empty sets. No Android app or device identity is asserted.
    app.blob={0x30,0x04,0x31,0x00,0x31,0x00};
    hidl_vec<Bytes> chain;
    auto att=km.attestKey(blob,{nonce,app},[&](ErrorCode code,const hidl_vec<Bytes>& certs) {
        if (code==ErrorCode::OK) chain=certs;
        else printf("ATTESTATION_ERROR=%d\n",int(code));
    });
    if (!att.isOk()) return false;
    uint64_t handle=0;
    bool opened=false;
    auto start=km.begin(KeyPurpose::SIGN,blob,{digest},{},[&](ErrorCode code,const Params&,uint64_t h) {
        if (code==ErrorCode::OK) { handle=h; opened=true; }
    });
    if (!start.isOk() || !opened) return false;
    auto done=km.finish(handle,{},challenge,{},{},{},[&](ErrorCode code,const Params&,const Bytes& sig) {
        if (code==ErrorCode::OK) signature=sig;
    });
    if (!done.isOk() || !signature.size()) return false;
    show("PUBLIC_DER",pub);
    show("SIGNATURE_DER",signature);
    for (const auto& cert : chain) show("CERT_DER",cert);
    puts("UNVERIFIED_PENDING_HEAD_CHECK");
    return true;
}

int main(int argc,char** argv) {
    setbuf(stdout,nullptr);
    if (argc!=2 || strlen(argv[1])!=64 || strspn(argv[1],"0123456789abcdef")!=64) return 2;
    Bytes challenge;
    challenge.resize(32);
    for (size_t i=0;i<32;i++) {
        unsigned byte=0;
        if (sscanf(argv[1]+i*2,"%2x",&byte)!=1) return 2;
        challenge[i]=byte;
    }
    puts("BODY_KM4_P256");
    struct stat st{};
    if (stat("/dev/hwbinder",&st) || !S_ISCHR(st.st_mode)) {
        puts("STOP no hardware Binder device"); return 3;
    }
    puts("LOOKUP IKeymasterDevice/default");
    // No Android property daemon in the RAM lab. Use the actual Binder
    // manager's remote lookup directly, with its normal access checks.
    using namespace android::hidl::manager::V1_2;
    auto context=android::hardware::ProcessState::self()->getContextObject(nullptr);
    if (!context) { puts("STOP no Binder context manager"); return 4; }
    auto manager=android::hardware::fromBinder<IServiceManager,BpHwServiceManager,BnHwServiceManager>(context);
    if (!manager) { puts("STOP no HIDL manager"); return 4; }
    auto result=manager->get(IKeymasterDevice::descriptor,"default");
    if (!result.isOk()) { puts("STOP HIDL lookup failed"); return 4; }
    android::sp<android::hidl::base::V1_0::IBase> base=result;
    if (!base) { puts("STOP Keymaster unavailable to client"); return 4; }
    auto typed=IKeymasterDevice::castFrom(base);
    if (!typed.isOk()) { puts("STOP Keymaster type mismatch"); return 4; }
    android::sp<IKeymasterDevice> km=typed;
    if (!km || !km->isRemote()) { puts("STOP no remote Keymaster 4.0"); return 4; }
    bool trusted=false;
    auto info=km->getHardwareInfo([&](SecurityLevel level,const auto&,const auto&) {
        trusted=level==SecurityLevel::TRUSTED_ENVIRONMENT;
    });
    if (!info.isOk() || !trusted) { puts("STOP no TEE provider"); return 5; }
    Params params;
    params.resize(6);
    params[0].tag=Tag::ALGORITHM; params[0].f.algorithm=Algorithm::EC;
    params[1].tag=Tag::EC_CURVE; params[1].f.ecCurve=EcCurve::P_256;
    params[2].tag=Tag::KEY_SIZE; params[2].f.integer=256;
    params[3].tag=Tag::PURPOSE; params[3].f.purpose=KeyPurpose::SIGN;
    params[4].tag=Tag::DIGEST; params[4].f.digest=Digest::SHA_2_256;
    params[5].tag=Tag::NO_AUTH_REQUIRED; params[5].f.boolValue=true;
    Bytes blob;
    bool policy=false;
    auto gen=km->generateKey(params,[&](ErrorCode code,const Bytes& key,const KeyCharacteristics& c) {
        if (code==ErrorCode::OK) { blob=key; policy=hardwarePolicy(c.hardwareEnforced); }
        else printf("GENERATE_ERROR=%d\n",int(code));
    });
    if (!gen.isOk() || !blob.size()) { puts("STOP key generation failed"); return 6; }
    if (!policy) puts("STOP hardware policy absent");
    bool signed_ok=policy && trial(*km,blob,challenge,params[4]);
    auto removed=km->deleteKey(blob);
    if (!removed.isOk() || ErrorCode(removed)!=ErrorCode::OK) {
        puts("STOP test key cleanup unconfirmed"); return 7;
    }
    puts("TEST_KEY_DELETED");
    return signed_ok ? 0 : 8;
}
