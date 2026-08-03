// src/lib/cloudbase.ts
// ⚠️ DEPRECATED — 已迁移至 FastAPI 自建后端
// 该文件保留作为历史参考，所有数据读写现在走 src/lib/api-client.ts
// 可安全删除，CloudBase SDK 也可从 package.json 移除

let app: any = null;
let db: any = null;
let auth: any = null;

// === 从环境变量读取（Next.js 中 NEXT_PUBLIC_ 前缀的变量可在客户端使用）===
const envId = process.env.NEXT_PUBLIC_CLOUDBASE_ENV_ID || "mindtrace-0g1edkjzd49af567";

// ============================================================
// 初始化
// ============================================================
export const initCloudBase = async () => {
  if (typeof window === "undefined") {
    console.warn("[CloudBase] 非浏览器环境，跳过初始化");
    return null;
  }

  if (app) return { app, db, auth };

  try {
    const { default: cloudbase } = await import("@cloudbase/js-sdk");
    app = cloudbase.init({ env: envId });
    db = app.database();
    auth = app.auth({ persistence: "local" });

    await auth.signInAnonymously();
    console.log("[CloudBase] 初始化 + 匿名登录成功，环境:", envId);
    return { app, db, auth };
  } catch (error: any) {
    console.error("[CloudBase] 初始化失败:", error);
    reportException(error, 'CloudBase.init');
    return null;
  }
};

// ============================================================
// 辅助：JSON 深拷贝（去除 undefined / 循环引用）
// ============================================================
const safeClone = (data: Record<string, any>) => {
  try {
    return JSON.parse(JSON.stringify(data));
  } catch {
    // 如果无法序列化（比如含 serverDate 等特殊对象），直接浅拷贝
    return { ...data };
  }
};

// ============================================================
// 查询
// ============================================================
export const getCollectionData = async (collectionName: string) => {
  const inst = await initCloudBase();
  if (!inst) return [];

  try {
    const res = await inst.db.collection(collectionName).get();
    return (res.data || []).map((item: any) => ({
      ...item,
      id: item.id || item._id,
    }));
  } catch (error: any) {
    console.error(`[CloudBase] 查询 ${collectionName} 失败:`, error);
    reportWarning(`查询集合失败: ${collectionName}`, 'CloudBase.getCollectionData', { error: error.message });
    return [];
  }
};

// ============================================================
// 添加
// ============================================================
export const addCollectionData = async (
  collectionName: string,
  data: Record<string, any>,
) => {
  const inst = await initCloudBase();
  if (!inst) return null;

  try {
    const clean = safeClone(data);
    // 不传 id/_id，让云端自动生成
    delete clean.id;
    delete clean._id;
    clean.createTime = new Date().toISOString();

    const res = await inst.db.collection(collectionName).add(clean);
    const docId = res.id || res._id;
    console.log(`[CloudBase] 添加 ${collectionName} 成功, id=${docId}`);
    return { ...clean, id: docId };
  } catch (error: any) {
    console.error(`[CloudBase] 添加 ${collectionName} 失败:`, error);
    reportException(error, `CloudBase.add`);
    return null;
  }
};

// ============================================================
// 更新（带 upsert：文档不存在则自动创建）
// ============================================================
export const updateCollectionData = async (
  collectionName: string,
  docId: string,
  data: Record<string, any>,
) => {
  const inst = await initCloudBase();
  if (!inst) return false;

  const clean = safeClone(data);
  delete clean.id;
  delete clean._id;
  clean.updateTime = new Date().toISOString();

  try {
    // 方案 1: 尝试用 .set() 做 upsert（最可靠）
    // .set() 在指定 id 的文档上覆盖写入，不存在则创建
    await inst.db.collection(collectionName).doc(docId).set(clean);
    console.log(`[CloudBase] set ${collectionName}/${docId} 成功`);
    return true;
  } catch (setError: any) {
    console.warn(`[CloudBase] .set() 失败，尝试 .update():`, setError.message);

    // 方案 2: set 失败则尝试 update
    try {
      await inst.db.collection(collectionName).doc(docId).update(clean);
      console.log(`[CloudBase] update ${collectionName}/${docId} 成功`);
      return true;
    } catch (updateError: any) {
      console.warn(`[CloudBase] .update() 也失败，尝试 .add():`, updateError.message);

      // 方案 3: 最终兜底 — 新建一条记录
      try {
        const addRes = await inst.db.collection(collectionName).add(clean);
        console.log(`[CloudBase] add 兜底成功, 新 id=${addRes.id || addRes._id}`);
        return true;
      } catch (addError: any) {
        console.error(`[CloudBase] 所有写入方案均失败:`, addError);
        reportException(addError, `CloudBase.write`);
        return false;
      }
    }
  }
};

// ============================================================
// 删除
// ============================================================
export const deleteCollectionData = async (collectionName: string, docId: string) => {
  const inst = await initCloudBase();
  if (!inst) return false;

  try {
    await inst.db.collection(collectionName).doc(docId).remove();
    console.log(`[CloudBase] 删除 ${collectionName}/${docId} 成功`);
    return true;
  } catch (error: any) {
    console.error(`[CloudBase] 删除 ${collectionName}/${docId} 失败:`, error);
    reportException(error, `CloudBase.delete`);
    return false;
  }
};
