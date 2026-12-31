# RC.15“上传后按人员或分组授权下载”GitHub 一手源码调研

日期：2026-12-30
范围：只研究上传后的用户/组只读下载授权、未授权拒绝、组成员变化、链接边界、撤销与默认私有；不讨论共同编辑、复杂角色、知识库或 AI，不修改 RC.15 产品代码。
方法：静态阅读 GitHub 上项目官方源码与官方文档，未运行上游系统，未做全量端点审计。结论限定于下文列出的 Web/DAV、现代文件下载和同步块下载调用链。

## 一、结论地图

三个项目都采用以下基本结构：

1. **授权主体有类型**：用户与组是不同授权记录；组记录保存组 ID，而不是授权当时的完整成员名单。
2. **下载是独立鉴权动作**：列表页可见、知道文件路径、持有内部链接，都不能代替下载时的当前身份与权限复验。
3. **组成员关系在读取时求值**：新组员可继承已有组授权；退组后，该组授权不再命中。若同一用户另有直接授权或其他组授权，那些授权独立存在，不能随退组一并误删。
4. **公开链接是另一种能力（capability），不是用户/组 ACL**：token、密码、过期时间只能证明“持有链接/密码”，不能证明“当前是某用户或仍在某组”。
5. **默认私有来自无授权即拒绝**：没有 owner、直接用户、当前组或显式公共记录命中时，不返回文件内容。撤销是删除/失效授权关系，不能把已下载到本地的副本收回。

对 RC.15 最值得直接借鉴的是：**小型 typed ACL + 每次下载实时鉴权 + 当前组成员关系 + 默认拒绝**。不需要移植这些产品的完整分享、再分享、协作编辑和角色体系。

---

## 二、Nextcloud server

本次固定源码为 [`nextcloud/server@744ddb1`](https://github.com/nextcloud/server/commit/744ddb179f23389fe3dbe91a85e21a0aab6e2517)，官方文档为 [`nextcloud/documentation@9334da8`](https://github.com/nextcloud/documentation/commit/9334da84c9c50c57c93fda79a035ae548bbd6cfe)。

### 2.1 授权记录如何表示用户与组

- [`OCP\Share\IShare`（`lib/public/Share/IShare.php`）](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/lib/public/Share/IShare.php) 定义 `TYPE_USER=0`、`TYPE_GROUP=1`、`TYPE_USERGROUP=2`、`TYPE_LINK=3`；用户、组和公开链接不是同一种接收者。
- [`DefaultShareProvider::create()`（`lib/private/Share20/DefaultShareProvider.php`）](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/lib/private/Share20/DefaultShareProvider.php) 向 `share` 表写入：
  - `share_type` 区分类型；`share_with` 在 user 时保存 UID，在 group 时保存 GID；
  - `item_source`/`file_source` 指向文件或目录节点；
  - `permissions` 保存权限位；`uid_initiator`、`uid_owner` 区分发起者和资源所有者；
  - link 另存 `token`、可选密码哈希、过期时间等，而不是把 link 当成用户授权。
- `TYPE_USERGROUP` 容易被误读为“展开的成员快照”。实际在 [`acceptShare()`、`move()`、`deleteFromSelf()` 与 `resolveGroupShares()`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/lib/private/Share20/DefaultShareProvider.php) 中，它是某个接收者对组分享的接受状态、目标路径或隐藏/权限例外记录，通过 `parent` 关联组主记录。自动接受流程也可能为当时组员生成这些个性记录，但授权候选仍由当前组关系决定，不能把个性记录当成完整的成员 ACL 快照。

### 2.2 下载时如何复验

已核对的主要 WebDAV 链路如下：

1. [`MountProvider::getSuperSharesForUser()`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/apps/files_sharing/lib/MountProvider.php) 分别查询当前用户的 user 与 group 分享，过滤权限为 0、非接受状态的记录，再形成共享挂载。
2. 对 group 分享，[`DefaultShareProvider::_getSharedWith()`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/lib/private/Share20/DefaultShareProvider.php) 先调用 `IGroupManager::getUserGroupIds($user)` 取**当前**组列表，再查询 `share_type=TYPE_GROUP AND share_with IN (...当前组...)`，最后叠加该用户的 `TYPE_USERGROUP` 例外。
3. [`OCA\DAV\Connector\Sabre\File::get()`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/apps/dav/lib/Connector/Sabre/File.php) 先检查 `$this->info->isReadable()`，随后通过文件视图 `fopen(..., 'rb')` 读取。
4. 对共享挂载，[`Cache::formatCacheEntry()`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/apps/files_sharing/lib/Cache.php) 将底层权限与 share 权限按位与，DAV 的 `isReadable()` 据此形成读权限门；[`SharedStorage::getPermissions()`、`isReadable()`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/apps/files_sharing/lib/SharedStorage.php) 也应用 super-share 权限。`SharedStorage::fopen()` 的读模式会转发到底层存储，并不是另一次完整 ACL 查询，所以各下载入口都必须经过同一可读检查。该类 `getDirectDownload()` 与 `getDirectDownloadById()` 明确返回 `false`，避免共享文件绕过分享层直下载。
5. [`Manager::checkShare()`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/lib/private/Share20/Manager.php) 在读取分享时处理过期及所有者/发起者失效；失效按 `ShareNotFound` 处理，不是“有记录就永久可读”。

因此，Nextcloud 不是只检查“是否有分享 URL”：接收者共享挂载的来源是当前身份与当前组，文件读取还受分享权限掩码约束。

### 2.3 组成员变化与撤销

- 新成员加入后，下一次按当前组列表查询即可命中既有组分享候选；退出后该组条件不再命中，无需重写组主记录。[`UserAddedToGroupListener`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/apps/files_sharing/lib/Listener/UserAddedToGroupListener.php) 默认自动接受新可见组分享；若 `sharing.enable_share_accept=true` 或 `sharing.force_share_accept=true`，则需先接受，未接受的分享不挂载（见上述官方用户文档）。
- [`DefaultShareProvider::userDeletedFromGroup()`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/lib/private/Share20/DefaultShareProvider.php) 还清理该用户在该组分享下的 `TYPE_USERGROUP` 个性记录；`groupDeleted()` 删除组主记录及其个性记录。
- [`ShareAPIController::deleteShare()`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/apps/files_sharing/lib/Controller/ShareAPIController.php) 区分“所有者撤销整个分享”和“接收者仅对自己隐藏”；[`DefaultShareProvider::delete()`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/lib/private/Share20/DefaultShareProvider.php) 对组撤销同时删除其子例外记录。
- **叠加边界**：[`MountProvider::buildSuperShares()`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/apps/files_sharing/lib/MountProvider.php) 对同一节点的多个有效分享合并权限。退出一个组不会撤销独立直接授权或其他组授权。

### 2.4 为什么链接不能替代权限

- [`ShareController::downloadShare()`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/apps/files_sharing/lib/Controller/ShareController.php) 通过 token 取 link 分享，再检查 READ、download 属性及分享有效性；这是 token 主导的公开分享链，不是当前用户/组成员鉴权链。
- [`Manager::generalChecks()`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/lib/private/Share20/Manager.php) 对 `TYPE_LINK` 要求接收者为空；密码校验只证明知道密码，不提供用户身份或组成员证明。
- 官方 [`user_manual/files/sharing.rst`](https://github.com/nextcloud/documentation/blob/9334da84c9c50c57c93fda79a035ae548bbd6cfe/user_manual/files/sharing.rst) 将 public link 与 internal user/group shares 分开说明。RC.15 若只允许指定人员/组，不能把公开 token 当成授权名单。

### 2.5 默认私有与最小借鉴

“默认私有”在源码结构上表现为：[`RootCollection::getChildForPrincipal()`](https://github.com/nextcloud/server/blob/744ddb179f23389fe3dbe91a85e21a0aab6e2517/apps/dav/lib/Files/RootCollection.php) 只让当前 UID 打开自己的 home，非本人得到空集合；没有分享记录就不会为他人生成共享挂载，文件仍可按所有者自身权限访问。这是应用层授权结论，不承诺系统管理员、宿主机、备份或已下载副本不可见。

**RC.15 可借鉴**：用户/组类型字段、组 ID 主记录、下载链集中复验、组外默认拒绝、禁止底层直下载绕过 ACL。无需引入 `TYPE_USERGROUP` 个性挂载、再分享、federation、circles 或完整权限位体系。

---

## 三、Seafile（Seahub + seafile-server）

本次固定源码为 [`haiwen/seahub@b9be681`](https://github.com/haiwen/seahub/commit/b9be681c2bc9598f967647fa3540305ab9c0886f)、[`haiwen/seafile-server@876fc90`](https://github.com/haiwen/seafile-server/commit/876fc90a9b1c09d5c138382eb7e7e944d33f3f4f)，官方手册为 [`haiwen/seafile-user-manual@43584f6`](https://github.com/haiwen/seafile-user-manual/commit/43584f64dcdc61e78f91cc925a0aa2054283f8a5)。

### 3.1 授权记录如何表示用户与组

- 用户分享由 [`server/share-mgr.c`](https://github.com/haiwen/seafile-server/blob/876fc90a9b1c09d5c138382eb7e7e944d33f3f4f/server/share-mgr.c) 的 `SharedRepo(repo_id, from_email, to_email, permission)` 表示；`seaf_share_manager_check_permission()` 按 `repo_id + to_email` 读取。
- 组分享由 [`server/repo-mgr.c` 的 `RepoGroup` 建表与 `seaf_repo_manager_add_group_repo()`](https://github.com/haiwen/seafile-server/blob/876fc90a9b1c09d5c138382eb7e7e944d33f3f4f/server/repo-mgr.c) 表示：核心字段为 `repo_id, group_id, user_name, permission`，其中 `user_name` 是分享所有者，`(group_id, repo_id)` 有唯一索引；没有成员列表列。
- [`SharedRepo.put/delete()`](https://github.com/haiwen/seahub/blob/b9be681c2bc9598f967647fa3540305ab9c0886f/seahub/api2/endpoints/shared_repos.py) 分别用 `share_type=personal/group` 选择用户邮箱或 `group_id`，撤销调用 `remove_share()` 或 `unset_group_repo()`。
- 公开分享链接是另一张模型：[`FileShare`（`seahub/share/models.py`）](https://github.com/haiwen/seahub/blob/b9be681c2bc9598f967647fa3540305ab9c0886f/seahub/share/models.py) 保存创建者、repo/path、token、密码、过期时间、下载权限和 scope；它不是 `SharedRepo`/`RepoGroup` 的替代品。

### 3.2 下载时如何复验

**现代文件下载路径：**

1. [`accessV2CB()`](https://github.com/haiwen/seafile-server/blob/876fc90a9b1c09d5c138382eb7e7e944d33f3f4f/fileserver/fileop.go) 在读取文件前调用 `checkFileAccess()`，由 fileserver 回调 Seahub，而不是仅凭路径或旧 token 放行。
2. [`InternalCheckFileOperationAccess.post()`](https://github.com/haiwen/seahub/blob/b9be681c2bc9598f967647fa3540305ab9c0886f/seahub/api2/endpoints/internal_api.py) 从 cookie 或账户 token 还原当前用户名，调用 `seafile_api.check_permission_by_path(repo_id, parent_path, username)`；无权限或下载权限不足返回 403。
3. [`check_folder_permission()`](https://github.com/haiwen/seahub/blob/b9be681c2bc9598f967647fa3540305ab9c0886f/seahub/views/__init__.py) 将无权限、RPC 异常和 `PERMISSION_INVISIBLE` 统一收敛为拒绝，体现 fail-closed。
4. 服务端 [`seaf_repo_manager_check_permission()`](https://github.com/haiwen/seafile-server/blob/876fc90a9b1c09d5c138382eb7e7e944d33f3f4f/server/repo-perm.c) 按 owner → personal share → group share → public 的顺序求值；`check_group_permission_by_user()` 每次先取当前用户组，再查 `RepoGroup.group_id IN (...)`。

**同步/块下载路径：**

- [`permissionCheckCB()`、`checkPermission()`、`getBlockInfo()`](https://github.com/haiwen/seafile-server/blob/876fc90a9b1c09d5c138382eb7e7e944d33f3f4f/fileserver/sync_api.go) 先验证 repo token，再经 `share.CheckPerm()` 鉴权后才读取块；`permissionCheckCB()` 明确使用 `skipCache=true` 重新检查。
- Go 实现 [`share.CheckPerm()`、`checkGroupPermByUser()`](https://github.com/haiwen/seafile-server/blob/876fc90a9b1c09d5c138382eb7e7e944d33f3f4f/fileserver/share/share.go) 同样实时查询当前 `GroupUser`，再匹配 `RepoGroup`，不是授权时展开成员。

**短期 fileserver token 路径：**

- [`download_file()`](https://github.com/haiwen/seahub/blob/b9be681c2bc9598f967647fa3540305ab9c0886f/seahub/views/file.py) 在调用 `get_fileserver_access_token()` 前，先按当前 `request.user` 的权限和 `can_download` 判定；文件服务器之后主要验证 token，而不是再次查询该用户的分享关系。因此“下载复验”与“token 验证”必须分开描述。
- [`web-accesstoken-mgr.c`](https://github.com/haiwen/seafile-server/blob/876fc90a9b1c09d5c138382eb7e7e944d33f3f4f/server/web-accesstoken-mgr.c) 将 token 绑定 `repo_id + obj_id + op + username + expire_time`，可设置一次性使用；这是经过授权后签发的受限下载凭据，不是长期 ACL。
- [`accessCB()`](https://github.com/haiwen/seafile-server/blob/876fc90a9b1c09d5c138382eb7e7e944d33f3f4f/fileserver/fileop.go) 核对 token 的操作类型后读取对应对象。已撤销 ACL 与已经签发且尚未过期的 token 是不同生命周期；[`seafile-session.c`](https://github.com/haiwen/seafile-server/blob/876fc90a9b1c09d5c138382eb7e7e944d33f3f4f/server/seafile-session.c) 在未配置时将 token TTL 设为 3600 秒。一次性 token 首用即删除，但可复用 token 不能被认为会随 ACL 撤销自动失效。

### 3.3 组成员变化怎样生效

当前组在每次权限求值时由 `GroupUser` 查询得到：新成员可命中既有 `RepoGroup`，退组后不再命中。直接用户授权与组授权分别查表；退组不会删除 `SharedRepo` 中独立的个人授权。

**重要时效边界**：[`sync_api.go`](https://github.com/haiwen/seafile-server/blob/876fc90a9b1c09d5c138382eb7e7e944d33f3f4f/fileserver/sync_api.go) 的 `permCache` 会缓存成功权限，`permExpireTime=7200`，过期清理由定时任务每 300 秒执行。部分块/同步读取使用 `skipCache=false`，所以不能笼统宣称“所有撤销都即时生效”；只有显式绕过缓存的路径（如 `permissionCheckCB()`）保证当次重新求值。RC.15 不应照搬这个延迟窗口。

### 3.4 为什么链接不能替代权限

- 官方 [`sharing_files_and_folders.md`](https://github.com/haiwen/seafile-user-manual/blob/43584f64dcdc61e78f91cc925a0aa2054283f8a5/en/sharing_collaboration/sharing_files_and_folders.md) 明确区分：share link 默认可被任何持链接者访问且无需登录；internal link 只允许已有 READ 权限的登录用户；share to user/group 则要求登录。
- [`InternalCheckShareLinkAccess`](https://github.com/haiwen/seahub/blob/b9be681c2bc9598f967647fa3540305ab9c0886f/seahub/api2/endpoints/internal_api.py) 检查链接存在、过期、密码/scope 和 `check_share_link_creator_permission()`。它复验的是**链接及其创建者当前是否仍有源权限**，不是把访问者变成某个组成员。
- `FileShare.user_scope` 虽可限定用户，但其默认是 `all_users`，且仍由 link 模型和 token 驱动；这与随组织成员变化的组 ACL 是不同语义。

### 3.5 撤销、默认私有与最小借鉴

- `SharedRepo`/`RepoGroup` 删除后，后续 `checkRepoSharePerm()` 无个人、当前组或显式 `InnerPubRepo` 命中便返回空权限，`checkPermission()` 返回 403。公共库也必须由单独的 `InnerPubRepo` 记录显式开启，并非上传即公开。
- link 可删除或过期；fileserver access token 另有 TTL/一次性语义。撤销 ACL、删除公开链接、作废已签发 token 应分别验证。
- **RC.15 可借鉴**：优先采用 `accessV2CB → checkFileAccess → 当前用户/组复验` 的模式；不使用长寿命下载 URL 代替权限；若不引入权限代次失效机制，就去掉正向鉴权缓存。无需引入 repo 级 admin/custom 权限、组织公共库或公共链接。

---

## 四、ownCloud core（交叉验证）

本次固定源码为 [`owncloud/core@5daa6cb`](https://github.com/owncloud/core/commit/5daa6cbec5421fea82bbee4d0c2671602bef113f)。

- [`OC\Share\Constants`（`lib/private/Share/Constants.php`）](https://github.com/owncloud/core/blob/5daa6cbec5421fea82bbee4d0c2671602bef113f/lib/private/Share/Constants.php) 同样定义 user=0、group=1、link=3。[`DefaultShareProvider::create()`](https://github.com/owncloud/core/blob/5daa6cbec5421fea82bbee4d0c2671602bef113f/lib/private/Share20/DefaultShareProvider.php) 用 `share_type + share_with` 表示用户/组，并保存文件节点、权限、所有者和过期时间；link 另存 token/密码。
- 组读取时，[`DefaultShareProvider::getSharedWith()`](https://github.com/owncloud/core/blob/5daa6cbec5421fea82bbee4d0c2671602bef113f/lib/private/Share20/DefaultShareProvider.php) 通过 `getUserGroups($user, 'sharing')` 获取当前组，再查询组分享；`resolveGroupShares()` 只叠加个人对组分享的接受/路径例外。
- [`MountProvider::getMountsForUser()`](https://github.com/owncloud/core/blob/5daa6cbec5421fea82bbee4d0c2671602bef113f/apps/files_sharing/lib/MountProvider.php) 仅挂载权限大于 0 且已接受的分享。[`File::get()`](https://github.com/owncloud/core/blob/5daa6cbec5421fea82bbee4d0c2671602bef113f/apps/dav/lib/Connector/Sabre/File.php) 先以共享权限形成的 `FileInfo::isReadable()` 拦截，再进入文件视图。[`SharedStorage::getPermissions()`、`isReadable()`、`fopen()`](https://github.com/owncloud/core/blob/5daa6cbec5421fea82bbee4d0c2671602bef113f/apps/files_sharing/lib/SharedStorage.php) 应用分享权限，但其读模式 `fopen()` 同样不是一次新的完整组权限查询。
- 退组时动态组查询失效，并由 [`userDeletedFromGroup()`](https://github.com/owncloud/core/blob/5daa6cbec5421fea82bbee4d0c2671602bef113f/lib/private/Share20/DefaultShareProvider.php) 清理个性记录；整体撤销由同一 provider 的 `delete()` 删除组主记录及子记录。
- [`ShareController::downloadShare()`](https://github.com/owncloud/core/blob/5daa6cbec5421fea82bbee4d0c2671602bef113f/apps/files_sharing/lib/Controllers/ShareController.php) 的公开链接链验证 token、可选密码和 READ 权限，依然不证明访问者身份。

**对 RC.15 的增量价值**：它在另一代码库中再次确认“组 ID 主记录 + 当前组查询 + 下载层分享权限”的结构；不需要搬入旧版接受状态、挂载和再分享复杂度。

---

## 五、对 RC.15 的最小可借鉴点

以下是最小规则，不是实施代码：

1. **授权记录只保留必要不变量**：文件/版本标识、资源所有者、`subject_type=user|group`、`subject_id`、只读下载许可、授权人/时间、撤销状态。用户与组共用记录结构但由类型判别，禁止把组名或显示名当稳定 ID。
2. **上传默认私有**：上传成功后只有所有者/指定上传者可读；不存在有效授权时必须拒绝其他用户。不要把“全员组”“公共库”“公开链接”设为隐含默认值。
3. **下载时重新计算有效授权**：先认证请求者，再在同一组织/tenant 与指定文件范围内检查：直接用户授权是否有效，或其**当前**任一组织是否持有有效组授权。任何 ACL、成员关系或存储查询异常都应 fail-closed，不能按“曾经允许”放行。
4. **组成员变化采用实时语义**：加入即继承组授权；退出即失去由该组提供的访问；重新加入可重新获得仍有效的组授权。直接用户授权不被退组误删；多个授权来源同时存在时按业务需要取只读并集。RC.15 不需要 Nextcloud 的个人挂载/隐藏例外。
5. **链接只定位，不授权**：RC.15 的内部 URL 即使包含文件 ID，也必须在服务端重新鉴权。若性能上必须使用短期下载 token，应绑定文件、用户、操作、过期时间，最好一次性；不能把 token 本身当成员证明，并需单独测试撤销后 token 的重放。
6. **撤销与缓存一起设计**：删除/停用授权后，下一次授权判定及新 token 签发必须失败；已签发 token 也必须按撤销策略失效或受严格 TTL/一次性限制，不能留成绕过 ACL 的长期后门。若使用权限缓存，应以 ACL/组成员代次失效或极短 TTL 限定，不能出现 Seafile 部分路径那种可长达约 2 小时的默示留存。恢复文件或备份不能自动复活已显式撤销的授权。
7. **验收只保留一个小组矩阵**：所有者、直接授权用户、组内用户、组外用户；覆盖从未授权、入组、退组、重新入组、直接授权与组授权叠加、整组撤销、单独撤人、错误 tenant、禁用用户、旧 URL/token 重放，以及成员服务故障时拒绝下载。

**明确不引入**：共同编辑、editor/manager 角色、再分享、公共链接、公开组织库、复杂自定义权限、知识库与 AI 接入。

## 六、证据边界

- 本报告核对的是主要下载链，不声称审计所有插件、预览器、第三方编辑器、federation 或历史 API。RC.15 实施时仍应逐一检查所有返回文件字节的端点。
- “入组/退组生效”指上述应用在重新求值时使用当前成员关系；上游 LDAP/组后端自身缓存不在本次验证范围。Seafile 的正向权限缓存已单独指出。
- 撤销对后续请求、重新挂载和重新鉴权有效；本次没有证明它能强制中断已经建立的 HTTP 流或已打开句柄。不同 Seafile 版本的权限缓存实现可能不同，本文的缓存结论只针对上述固定 commit；org/Pro 的额外权限求值不外推。
- 撤销只能阻止后续服务端读取，不能追回接收者此前已下载、同步或备份的内容；“默认私有”也不等于对服务器管理员或存储介质加密。
