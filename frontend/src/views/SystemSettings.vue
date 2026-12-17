<template>
  <div style="padding: 24px; background: #fff; min-height: 100%;">
    <h2 style="margin-bottom: 24px;">系统设置</h2>
    
    <a-tabs v-model:activeKey="activeKey">
      <!-- 统一字典管理 Tab -->
      <a-tab-pane key="dictionary" tab="字典管理">
        <a-spin :spinning="loading || bruteLoading">
            <div style="display: flex; gap: 0; height: calc(100vh - 180px); min-height: 580px; border: 1px solid #f0f0f0; border-radius: 4px; overflow: hidden;"> <!-- 左侧语义化菜单与独立滚动 -->
            <div style="width: 256px; flex-shrink: 0; border-right: 1px solid #f0f0f0; background: #fff; display: flex; flex-direction: column;">
              <div style="padding: 16px; border-bottom: 1px solid #f5f5f5;">
                <div style="display: flex; align-items: center; gap: 8px; margin-bottom: 10px;">
                  <a-select v-model:value="fileTargetType" style="flex: 1;" size="small">
                    <a-select-option value="asset">资产发现字典</a-select-option>
                    <a-select-option value="brute">弱口令字典</a-select-option>
                  </a-select>
                  <a-tooltip title="新建或上传的自定义字典会持久化到data/xingxun目录；需在对应扫描配置或插件中引用后才会参与扫描。">
                    <info-circle-outlined class="setting-help-icon" />
                  </a-tooltip>
                </div>
                <div style="display: flex; gap: 8px; margin-bottom: 10px;">
                  <a-button size="small" style="flex: 1;" @click="openCreateDictionary">新建字典</a-button>
                  <a-upload
                    accept=".txt,text/plain"
                    :show-upload-list="false"
                    :customRequest="handleDictionaryUpload"
                  >
                    <a-button size="small" :loading="dictionaryFileLoading">上传 .txt</a-button>
                  </a-upload>
                </div>
                <a-input-search v-model:value="menuSearch" placeholder="搜索字典名称..." style="width: 100%; border-radius: 4px;" />
              </div>
              <div style="flex: 1; overflow-y: auto;">
                <a-menu
                  v-model:selectedKeys="unifiedSelectedKeys"
                  v-model:openKeys="menuOpenKeys"
                  mode="inline"
                  :style="{ borderRight: 'none' }"
                  @select="handleUnifiedMenuSelect"
                >
                  <a-sub-menu v-for="group in filteredTreeData" :key="group.key">
                    <template #title>
                      <span style="font-weight: 600; color: #1f2329;">{{ group.title }}</span>
                    </template>
                    <a-menu-item v-for="item in group.children" :key="item.key" style="height: auto; line-height: normal; padding-top: 8px; padding-bottom: 8px;">
                      <div style="display: flex; flex-direction: column; gap: 4px;">
                        <span style="color: #333; font-size: 13px; font-weight: 500;">
                          {{ item.mainTitle }}
                          <a-tag v-if="!item.builtin" color="green" style="margin-left: 4px; font-size: 10px; line-height: 16px;">自定义</a-tag>
                        </span>
                        <span style="color: #8f959e; font-size: 11px;">{{ item.subTitle }}</span>
                      </div>
                    </a-menu-item>
                  </a-sub-menu>
                </a-menu>
              </div>
            </div>

            <!-- 右侧统一操作面板 -->
            <div style="flex: 1; overflow: hidden; display: flex; flex-direction: column; min-width: 0; background: #fff;">

              <!-- 未选中时占位（健康看板） -->
              <div v-if="!unifiedSelectedType" style="flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; color: #555; gap: 16px; overflow-y: auto;">
                <div style="font-size: 48px; margin-bottom: 8px;">📊</div>
                <h3 style="margin: 0; color: #333; font-weight: bold;">字典库健康概览</h3>
                <div style="display: flex; gap: 24px; margin-top: 16px;">
                  <div style="text-align: center; background: #f0f5ff; padding: 20px 32px; border-radius: 8px; border: 1px solid #d6e4ff; min-width: 160px;">
                    <div style="font-size: 28px; font-weight: bold; color: #1890ff;">{{ dictList.length }}</div>
                    <div style="font-size: 13px; color: #555; margin-top: 6px;">核心资产字典数</div>
                  </div>
                  <div style="text-align: center; background: #fff7e6; padding: 20px 32px; border-radius: 8px; border: 1px solid #ffd8bf; min-width: 160px;">
                    <div style="font-size: 28px; font-weight: bold; color: #fa8c16;">{{ bruteDictList.length }}</div>
                    <div style="font-size: 13px; color: #555; margin-top: 6px;">弱口令字典数</div>
                  </div>
                </div>
                <div style="font-size: 13px; color: #999; margin-top: 24px;">👈 请在左侧选择要管理的字典文件</div>
              </div>

              <!-- 统一操作面板（沉浸式预览与悬浮操作） -->
              <div v-else style="flex: 1; display: flex; flex-direction: column; overflow: hidden;">
                <!-- 头部标题与操作栏 -->
                <div style="padding: 24px; border-bottom: 1px solid #f0f0f0; display: flex; justify-content: space-between; align-items: flex-start; background: #fff; flex-shrink: 0;">
                   <div>
                     <div style="display: flex; align-items: center; gap: 12px; margin-bottom: 8px;">
                       <h3 style="margin: 0; font-size: 18px; font-weight: 600; color: #1f2329;">{{ unifiedSelectedName }}</h3>
                       <a-tag :color="unifiedSelectedType === 'asset' ? 'blue' : 'orange'" style="margin: 0;">
                         {{ unifiedSelectedType === 'asset' ? '资产发现字典' : '弱口令字典' }}
                       </a-tag>
                       <a-tag :color="unifiedSelectedBuiltin ? 'default' : 'green'" style="margin: 0;">
                         {{ unifiedSelectedBuiltin ? '内置' : '自定义' }}
                       </a-tag>
                     </div>
                     <div style="color: #8f959e; font-size: 13px;">{{ unifiedSelectedDesc }} | 共 <span style="font-weight: 600; color: #333;">{{ totalLines }}</span> 行记录</div>
                   </div>
                   <div style="display: flex; gap: 12px;">
                     <a-button v-if="!unifiedSelectedBuiltin" @click="openRenameDictionary">重命名</a-button>
                     <a-popconfirm
                       v-if="!unifiedSelectedBuiltin"
                       title="确定删除该自定义字典文件吗？"
                       ok-text="删除"
                       ok-type="danger"
                       @confirm="handleDeleteDictionaryFile"
                     >
                       <a-button danger>删除文件</a-button>
                     </a-popconfirm>
                     <a-button @click="searchDrawerVisible = true">
                       <template #icon><span style="margin-right:4px;">🔍</span></template> 检索与清理
                     </a-button>
                     <a-button type="primary" @click="appendDrawerVisible = true">
                       <template #icon><span style="margin-right:4px;">➕</span></template> 追加数据
                     </a-button>
                   </div>
                </div>
                
                <!-- 沉浸式内容预览 -->
                <div style="flex: 1; overflow-y: auto; padding: 24px; background: #fcfcfc;">
                   <div style="background: #fff; border-radius: 8px; border: 1px solid #f0f0f0; padding: 20px; box-shadow: 0 1px 2px rgba(0,0,0,0.02);">
                     <div style="font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace; font-size: 13px; color: #333; line-height: 1.6; white-space: pre-wrap; word-break: break-all;">
                       <div v-if="!previewContent" style="color: #bbb; text-align: center; padding: 60px 0;">该字典暂无内容</div>
                       <template v-else>{{ previewContent }}</template>
                     </div>
                     <div v-if="totalLines > previewLimit" style="text-align: center; margin-top: 24px; padding-top: 16px; border-top: 1px dashed #eee; color: #999; font-size: 12px;">
                       仅预览前 {{ previewLimit }} 行内容
                     </div>
                   </div>
                </div>
              </div>

            </div>
          </div>
        </a-spin>

        <!-- 追加数据抽屉 -->
        <a-drawer v-model:open="appendDrawerVisible" title="追加字典数据" placement="right" width="450">
          <div style="margin-bottom: 12px; color: #555; font-size: 13px;">请粘贴要追加的条目（每行一个）：</div>
          <a-textarea v-model:value="newEntries" :rows="25" placeholder="例如：
admin
root" style="font-family: monospace; font-size: 12px; margin-bottom: 24px;" />
          <div style="display: flex; justify-content: flex-end; gap: 12px;">
            <a-button @click="appendDrawerVisible = false">取消</a-button>
            <a-button type="primary" @click="handleAppendAndClose" :loading="submitLoading" :disabled="!newEntries.trim()">提交保存</a-button>
          </div>
        </a-drawer>

        <!-- 搜索清理抽屉 -->
        <a-drawer v-model:open="searchDrawerVisible" title="检索与清理" placement="right" width="450">
          <div style="margin-bottom: 24px;">
            <div style="margin-bottom: 8px; font-weight: 500; font-size: 14px;">🎯 精准检索</div>
            <a-input-search
              v-model:value="searchKeyword"
              placeholder="输入关键词精确搜索条目"
              @search="handleSearch"
              :loading="searchLoading"
            >
              <template #enterButton><a-button type="primary">搜索</a-button></template>
            </a-input-search>
            
            <div v-if="searchResult !== null" style="margin-top: 12px;">
              <div v-if="searchResult.length > 0" style="margin-bottom: 8px; color: #52c41a; font-size: 13px;">✅ 找到 {{ searchResult.length }} 条匹配项</div>
              <div v-else style="margin-bottom: 8px; color: #ff4d4f; font-size: 13px;">❌ 未找到匹配条目</div>
              <div v-if="searchResult.length > 0" style="max-height: 300px; overflow-y: auto;">
                <div v-for="(item, idx) in searchResult" :key="idx" style="display: flex; align-items: center; justify-content: space-between; padding: 6px 12px; border-bottom: 1px solid #f0f0f0; background: #fafafa; margin-bottom: 4px; border-radius: 4px;">
                  <span style="font-family: monospace; font-size: 12px; word-break: break-all; color: #333;">{{ item }}</span>
                  <a-button type="text" danger size="small" @click="handleDeleteSingle(item)" :loading="deleteLoading">删除</a-button>
                </div>
              </div>
              <div v-if="searchResult.length === 100" style="color: #faad14; font-size: 12px; margin-top: 8px;">* 仅显示前 100 条，请细化关键词</div>
            </div>
          </div>
          
          <a-divider />
          
          <div>
            <div style="margin-bottom: 8px; font-weight: 500; font-size: 14px; color: #ff4d4f;">🗑️ 批量删除</div>
            <div style="margin-bottom: 8px; color: #888; font-size: 12px;">输入要删除的准确条目，每行一个：</div>
            <a-textarea v-model:value="batchDeleteEntries" :rows="10" placeholder="例如：
admin123
123456" style="font-family: monospace; font-size: 12px; margin-bottom: 16px;" />
            <a-button danger block @click="handleDeleteBatchCustom" :loading="deleteLoading" :disabled="!batchDeleteEntries.trim()">执行批量删除</a-button>
          </div>
        </a-drawer>

        <a-modal
          v-model:open="createDictionaryVisible"
          title="新建自定义字典"
          :confirm-loading="dictionaryFileLoading"
          @ok="handleCreateDictionary"
        >
          <a-form layout="vertical">
            <a-form-item label="字典类型">
              <a-radio-group v-model:value="fileTargetType">
                <a-radio value="asset">资产发现字典</a-radio>
                <a-radio value="brute">弱口令字典</a-radio>
              </a-radio-group>
            </a-form-item>
            <a-form-item label="文件名" required>
              <a-input v-model:value="createDictionaryForm.name" placeholder="例如：my_custom_dict.txt" />
            </a-form-item>
            <a-form-item label="初始内容">
              <a-textarea
                v-model:value="createDictionaryForm.content"
                :rows="10"
                placeholder="可留空，也可每行填写一个字典条目"
              />
            </a-form-item>
          </a-form>
        </a-modal>

        <a-modal
          v-model:open="renameDictionaryVisible"
          title="重命名自定义字典"
          :confirm-loading="dictionaryFileLoading"
          @ok="handleRenameDictionary"
        >
          <a-form layout="vertical">
            <a-form-item label="原文件名">
              <a-input :value="unifiedSelectedName" disabled />
            </a-form-item>
            <a-form-item label="新文件名" required>
              <a-input v-model:value="renameDictionaryName" placeholder="必须以 .txt 结尾" />
            </a-form-item>
          </a-form>
        </a-modal>
      </a-tab-pane>

      <!-- CDN 字典管理 Tab -->
      <a-tab-pane key="cdn" tab="CDN字典管理" force-render>
        <div style="margin-bottom: 16px; display: flex; justify-content: space-between;">
          <div style="display: flex; gap: 8px;">
            <a-button type="primary" @click="openCdnModal()">添加CDN特征</a-button>
            <a-upload
              name="file"
              :show-upload-list="false"
              :customRequest="handleCdnImport"
              accept=".json"
            >
              <a-button>一键导入CDN</a-button>
            </a-upload>
          </div>
          <a-button type="primary" style="background-color: #52c41a; border-color: #52c41a;" @click="saveCdnData" :loading="cdnSaveLoading">保存全量更改到服务器</a-button>
        </div>
        
        <a-table 
          :dataSource="cdnList" 
          :columns="cdnColumns" 
          rowKey="name"
          :pagination="{ pageSize: 20 }"
          size="middle"
          :loading="cdnLoading"
        >
          <template #bodyCell="{ column, record, index }">
            <template v-if="column.key === 'cname_domain'">
              <div style="max-height: 100px; overflow-y: auto;">
                <a-tag v-for="cname in (record.cname_domain || [])" :key="cname" color="blue" style="margin-bottom: 4px;">{{ cname }}</a-tag>
              </div>
            </template>
            <template v-else-if="column.key === 'ip_cidr'">
              <div style="max-height: 100px; overflow-y: auto;">
                <a-tag v-for="ip in (record.ip_cidr || [])" :key="ip" color="green" style="margin-bottom: 4px;">{{ ip }}</a-tag>
              </div>
            </template>
            <template v-else-if="column.key === 'action'">
              <a-button type="link" @click="openCdnModal(record, index)">编辑</a-button>
              <a-popconfirm title="确定要删除该CDN特征吗？此操作需点击右上角保存后才能持久化" @confirm="deleteCdnItem(index)">
                <a-button type="link" danger>删除</a-button>
              </a-popconfirm>
            </template>
          </template>
        </a-table>

        <!-- CDN 编辑弹窗 -->
        <a-modal
          v-model:open="cdnModalVisible"
          :title="isEditingCdn ? '编辑CDN特征' : '添加CDN特征'"
          @ok="submitCdnModal"
          width="700px"
          destroyOnClose
        >
          <a-form :model="currentCdnForm" :label-col="{ span: 4 }" :wrapper-col="{ span: 19 }" style="margin-top: 20px;">
            <a-form-item label="CDN名称" required>
              <a-input v-model:value="currentCdnForm.name" placeholder="例如：阿里云CDN" />
            </a-form-item>
            <a-form-item label="CNAME后缀">
              <a-textarea v-model:value="currentCdnForm.cnameText" :rows="4" placeholder="每行输入一个CNAME后缀，如: kunlunpi.com" />
            </a-form-item>
            <a-form-item label="IP网段(CIDR)">
              <a-textarea v-model:value="currentCdnForm.ipText" :rows="4" placeholder="每行输入一个IP网段，如: 103.21.244.0/22" />
            </a-form-item>
          </a-form>
        </a-modal>
      </a-tab-pane>

      <!-- 安全策略管理 Tab -->
      <a-tab-pane key="security" tab="安全策略管理" force-render>
        <div style="max-width: 1000px; padding-bottom: 40px;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px;">
            <span style="color: #888;">
              此处的配置项用于全局的安全限制，防止系统对指定范围的 IP 或域名发起扫描。保存后立即生效，无需重启。
            </span>
            <a-button type="primary" style="background-color: #52c41a; border-color: #52c41a;" @click="saveSecurityPolicy" :loading="securitySaveLoading">
              保存安全策略
            </a-button>
          </div>
          <a-spin :spinning="securityLoading">
            <a-form layout="vertical">
              <a-form-item label="IP 黑名单 (支持 CIDR，如 127.0.0.0/8, 192.168.0.0/16，每行一个)">
                <a-textarea v-model:value="securityForm.blackIpsText" :rows="8" placeholder="例如：\n127.0.0.0/8\n10.0.0.0/8" />
              </a-form-item>
              
              <a-form-item label="禁止扫描域名 (支持后缀匹配，如 gov.cn, edu.cn，每行一个)">
                <a-textarea v-model:value="securityForm.forbiddenDomainsText" :rows="8" placeholder="例如：\ngov.cn\nedu.cn" />
              </a-form-item>
            </a-form>
          </a-spin>
        </div>
      </a-tab-pane>
      <!-- 性能与并发配置 Tab -->
      <a-tab-pane key="performance" tab="性能与并发配置" force-render>
        <div style="max-width: 1100px; padding-bottom: 40px;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px;">
            <span style="color: #888;">
              未手动修改时使用代码内置默认值；修改后保存到 MongoDB。扫描组件参数用于新任务，进程启动参数需要重启对应容器。
            </span>
            <a-button
              type="primary"
              style="background-color: #52c41a; border-color: #52c41a;"
              @click="savePerformanceConfig"
              :loading="performanceSaveLoading"
              :disabled="performanceLoading || generalLoading"
            >
              保存性能配置
            </a-button>
          </div>
          <a-spin :spinning="performanceLoading || generalLoading">
            <a-alert
              type="info"
              show-icon
              :message="`当前容器检测到 ${performanceCpuCapacity} 个可用 CPU；扫描任务 Worker 最大并发为 ${performanceMaxConcurrency}`"
              style="margin-bottom: 16px;"
            />
            <a-card title="域名爆破并发" size="small" style="margin-bottom: 16px;">
              <a-alert
                type="info"
                show-icon
                message="两项配置分别控制常规爆破和 DNS 智能生成，相互独立，仅对新任务生效。同时运行多个扫描任务时，服务器总 DNS 压力还会受扫描 Worker 并发数影响。"
                style="margin-bottom: 16px;"
              />
              <a-row :gutter="24">
                <a-col :span="12">
                  <a-form-item>
                    <template #label>
                      <span>常规域名爆破并发数</span>
                      <a-tooltip title="保存值会原样传给MassDNS，不会再按CPU核数隐式调整。1核4GB服务器建议50～100，默认100；设置过高可能造成UDP丢包、公共DNS限速，反而减少结果。">
                        <info-circle-outlined class="setting-help-icon" />
                      </a-tooltip>
                      <a-tag color="green" style="margin-left: 8px;">新任务生效</a-tag>
                    </template>
                    <a-input-number
                      v-model:value="generalForm.domain_brute_concurrent"
                      :min="1"
                      :max="5000"
                      style="width: 100%;"
                    />
                    <div style="margin-top: 6px; color: #999; font-size: 12px; line-height: 1.5;">
                      字典子域名通过 MassDNS 验证时的实际并发，范围 1～5000。
                    </div>
                  </a-form-item>
                </a-col>
                <a-col :span="12">
                  <a-form-item>
                    <template #label>
                      <span>DNS 智能生成并发数</span>
                      <a-tooltip title="保存值会原样传给AltDNS使用的MassDNS，不会按CPU核数隐式调整。1核4GB服务器建议50～100；同时运行多个任务时DNS请求压力会叠加。">
                        <info-circle-outlined class="setting-help-icon" />
                      </a-tooltip>
                      <a-tag color="green" style="margin-left: 8px;">新任务生效</a-tag>
                    </template>
                    <a-input-number
                      v-model:value="generalForm.alt_dns_concurrent"
                      :min="1"
                      :max="5000"
                      style="width: 100%;"
                    />
                    <div style="margin-top: 6px; color: #999; font-size: 12px; line-height: 1.5;">
                      智能组合候选通过 MassDNS 验证时的实际并发，范围 1～5000。
                    </div>
                  </a-form-item>
                </a-col>
              </a-row>
            </a-card>
            <a-card
              v-for="group in performanceGroups"
              :key="group.name"
              :title="group.name"
              size="small"
              style="margin-bottom: 16px;"
            >
              <a-row :gutter="24">
                <a-col v-for="option in group.options" :key="option.key" :span="12">
                  <a-form-item>
                    <template #label>
                      <span>{{ option.label }}</span>
                      <a-tooltip :title="option.description">
                        <info-circle-outlined class="setting-help-icon" />
                      </a-tooltip>
                      <a-tag v-if="option.restart_required" color="orange" style="margin-left: 8px;">需重启</a-tag>
                      <a-tag v-else color="green" style="margin-left: 8px;">{{ option.effect_label || '新任务生效' }}</a-tag>
                    </template>
                    <a-input-number
                      v-model:value="performanceForm[option.key]"
                      :min="option.minimum"
                      :max="option.maximum"
                      style="width: 100%;"
                    />
                    <div style="margin-top: 6px; color: #999; font-size: 12px; line-height: 1.5;">
                      默认 {{ option.default }}，范围 {{ option.minimum }}～{{ option.maximum }}。{{ option.description }}
                    </div>
                  </a-form-item>
                </a-col>
              </a-row>
            </a-card>
          </a-spin>
        </div>
      </a-tab-pane>

      <!-- 三方 API 配置 Tab -->
      <a-tab-pane key="api_config" tab="三方 API 配置" force-render>
        <div style="max-width: 1000px; padding-bottom: 40px;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px;">
            <span style="color: #888;">
              此处的配置项用于三方情报或搜索接口的 API 凭证管理，配置保存后将动态应用至对应的域名/资产收集任务。
            </span>
            <a-button type="primary" style="background-color: #52c41a; border-color: #52c41a;" @click="saveGeneralConfig" :loading="generalSaveLoading">
              保存 API 配置
            </a-button>
          </div>
          
          <a-spin :spinning="generalLoading">
            <a-form layout="vertical">
              
              <!-- 1. 空间测绘情报 -->
              <a-card title="🌐 空间测绘情报 (FOFA)" size="small" style="margin-bottom: 16px; border-radius: 6px;">
                <a-row :gutter="24">
                  <a-col :span="12">
                    <a-form-item label="FOFA URL" style="margin-bottom: 12px;">
                      <a-input v-model:value="generalForm.fofa_url" placeholder="例如：https://fofa.info" />
                    </a-form-item>
                  </a-col>
                  <a-col :span="12">
                    <a-form-item label="FOFA KEY" style="margin-bottom: 12px;">
                      <a-input-password v-model:value="generalForm.fofa_key" placeholder="请输入您的 FOFA API KEY" />
                    </a-form-item>
                  </a-col>
                  <a-col :span="12">
                    <a-form-item style="margin-bottom: 0;">
                      <template #label>
                        <span>最大查询页数 (Max Page)</span>
                        <a-tooltip title="单次FOFA查询最多请求的页数。数值越大，返回资产可能越多，但会增加API额度消耗和任务时间。"><info-circle-outlined class="setting-help-icon" /></a-tooltip>
                      </template>
                      <a-input-number v-model:value="generalForm.fofa_max_page" :min="1" style="width: 100%" />
                    </a-form-item>
                  </a-col>
                  <a-col :span="12">
                    <a-form-item style="margin-bottom: 0;">
                      <template #label>
                        <span>每页条数 (Page Size)</span>
                        <a-tooltip title="FOFA每次API请求的返回条数，受FOFA账号权限和服务端限制；设置过大可能被服务端截断。"><info-circle-outlined class="setting-help-icon" /></a-tooltip>
                      </template>
                      <a-input-number v-model:value="generalForm.fofa_page_size" :min="1" style="width: 100%" />
                    </a-form-item>
                  </a-col>
                </a-row>
              </a-card>

              <a-card title="🏢 企业资产查询数据源" size="small" style="margin-bottom: 16px; border-radius: 6px;">
                <a-row :gutter="24">
                  <a-col :span="12">
                    <a-form-item label="启用风鸟" style="margin-bottom: 12px;">
                      <a-switch v-model:checked="generalForm.riskbird_enabled" />
                    </a-form-item>
                    <a-form-item label="风鸟 Cookie Token" style="margin-bottom: 8px;">
                      <a-input-password v-model:value="generalForm.riskbird_token" :disabled="!generalForm.riskbird_enabled" placeholder="只填写 Cookie 中 token= 后面的值" />
                    </a-form-item>
                    <div style="color: #999; font-size: 12px; line-height: 1.6;">
                      系统请求时自动组装 Cookie: token=xxx，不需要填写完整 Cookie。
                    </div>
                  </a-col>
                </a-row>
              </a-card>

              <a-card title="🔍 搜索引擎 & 开源情报" size="small" style="margin-bottom: 16px; border-radius: 6px;">
                <a-row :gutter="24">
                  <a-col :span="8">
                    <a-form-item style="margin-bottom: 0;">
                      <template #label>
                        <span>GitHub Token</span>
                        <a-tooltip title="用于GitHub代码泄露监控、CVE雷达、工具库和黑客动态监控的GitHub API请求。"><info-circle-outlined class="setting-help-icon" /></a-tooltip>
                      </template>
                      <a-input-password v-model:value="generalForm.github_token" placeholder="请输入您的 GitHub PAT" />
                    </a-form-item>
                  </a-col>
                  <a-col :span="8">
                    <a-form-item style="margin-bottom: 0;">
                      <template #label>
                        <span>360搜索 Cookie</span>
                        <a-tooltip title="仅在域名收集调用360搜索时使用，用于降低反爬拦截。应填写浏览器请求中的完整Cookie字符串。"><info-circle-outlined class="setting-help-icon" /></a-tooltip>
                      </template>
                      <a-input-password v-model:value="generalForm.so_search_cookie" placeholder="so_search_cookie" />
                    </a-form-item>
                  </a-col>
                  <a-col :span="8">
                    <a-form-item style="margin-bottom: 0;">
                      <template #label>
                        <span>必应搜索 Cookie</span>
                        <a-tooltip title="仅在域名收集调用必应搜索时使用。应填写浏览器访问必应时请求头中的完整Cookie字符串。"><info-circle-outlined class="setting-help-icon" /></a-tooltip>
                      </template>
                      <a-input-password v-model:value="generalForm.bing_search_cookie" placeholder="请输入必应搜索 Cookie" />
                    </a-form-item>
                  </a-col>
                  <a-col :span="12" style="margin-top: 12px;">
                    <a-form-item style="margin-bottom: 0;">
                      <template #label>
                        <span>&#x0033;&#x0036;&#x0030;&#x641C;&#x7D22;&#x8BED;&#x6CD5;</span>
                        <a-tooltip title="&#x6BCF;&#x884C;&#x4E00;&#x6761;&#x67E5;&#x8BE2;&#x8BED;&#x6CD5;&#xFF0C;&#x5FC5;&#x987B;&#x5305;&#x542B; {domain} &#x5360;&#x4F4D;&#x7B26;&#x3002;&#x7CFB;&#x7EDF;&#x4F1A;&#x6309;&#x987A;&#x5E8F;&#x6267;&#x884C;&#x6240;&#x6709;&#x975E;&#x7A7A;&#x8BED;&#x6CD5;&#xFF1B;&#x5355;&#x6761;&#x5931;&#x8D25;&#x6216;&#x65E0;&#x7ED3;&#x679C;&#x4E0D;&#x4F1A;&#x963B;&#x6B62;&#x540E;&#x7EED;&#x8BED;&#x6CD5;&#x3002;"><info-circle-outlined class="setting-help-icon" /></a-tooltip>
                      </template>
                      <a-textarea v-model:value="generalForm.so_search_query_templates" :rows="6" placeholder="site:&quot;{domain}&quot;" />
                    </a-form-item>
                  </a-col>
                  <a-col :span="12" style="margin-top: 12px;">
                    <a-form-item style="margin-bottom: 0;">
                      <template #label>
                        <span>&#x5FC5;&#x5E94;&#x641C;&#x7D22;&#x8BED;&#x6CD5;</span>
                        <a-tooltip title="&#x6BCF;&#x884C;&#x4E00;&#x6761;&#x67E5;&#x8BE2;&#x8BED;&#x6CD5;&#xFF0C;&#x5FC5;&#x987B;&#x5305;&#x542B; {domain} &#x5360;&#x4F4D;&#x7B26;&#x3002;&#x7CFB;&#x7EDF;&#x4F1A;&#x6309;&#x987A;&#x5E8F;&#x6267;&#x884C;&#x6240;&#x6709;&#x975E;&#x7A7A;&#x8BED;&#x6CD5;&#xFF1B;&#x5355;&#x6761;&#x5931;&#x8D25;&#x6216;&#x65E0;&#x7ED3;&#x679C;&#x4E0D;&#x4F1A;&#x963B;&#x6B62;&#x540E;&#x7EED;&#x8BED;&#x6CD5;&#x3002;"><info-circle-outlined class="setting-help-icon" /></a-tooltip>
                      </template>
                      <a-textarea v-model:value="generalForm.bing_search_query_templates" :rows="6" placeholder="site:{domain}" />
                    </a-form-item>
                  </a-col>
                  <a-col :span="24" style="margin-top: 12px;">
                    <a-form-item style="margin-bottom: 0;">
                      <template #label>
                        <span>搜索引擎 User-Agent</span>
                        <a-tooltip title="可选。使用Cookie时建议填写获取该Cookie的同一浏览器User-Agent，以减少搜索结果被降级或触发验证；留空使用系统内置的现代浏览器值。"><info-circle-outlined class="setting-help-icon" /></a-tooltip>
                      </template>
                      <a-input v-model:value="generalForm.search_engine_user_agent" placeholder="可在浏览器控制台输入 navigator.userAgent 获取" />
                    </a-form-item>
                  </a-col>
                </a-row>
              </a-card>

            </a-form>
          </a-spin>
        </div>
      </a-tab-pane>

      <!-- 消息推送与回调 Tab -->
      <a-tab-pane key="message_push" tab="消息推送与回调" force-render>
        <div style="max-width: 1100px; padding-bottom: 40px;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px;">
            <span style="color: #888;">
              此处的配置项用于监控任务结束后的结果推送以及自动化 Webhook 接口回调。
            </span>
            <a-button type="primary" style="background-color: #52c41a; border-color: #52c41a;" @click="saveGeneralConfig" :loading="generalSaveLoading">
              保存推送配置
            </a-button>
          </div>

          <a-spin :spinning="generalLoading">
            <a-form layout="vertical">
              
              <!-- 1. 订阅消息类型 -->
              <a-card title="🔔 订阅消息类型" size="small" style="margin-bottom: 16px; border-radius: 6px; border-left: 4px solid #1890ff;">
                <a-checkbox-group v-model:value="generalForm.push_options" style="width: 100%;">
                  <a-row>
                    <a-col :span="6" style="margin-bottom: 8px;"><a-checkbox value="task_complete">资产侦察任务完成</a-checkbox></a-col>
                    <a-col :span="6" style="margin-bottom: 8px;"><a-checkbox value="github_leak">GitHub 关键字告警</a-checkbox></a-col>
                    <a-col :span="6" style="margin-bottom: 8px;"><a-checkbox value="github_cve">GitHub CVE 更新</a-checkbox></a-col>
                    <a-col :span="6" style="margin-bottom: 8px;"><a-checkbox value="github_tools">GitHub 武器库更新</a-checkbox></a-col>
                    <a-col :span="6"><a-checkbox value="github_hackers">GitHub 黑客动态监控</a-checkbox></a-col>
                    <a-col :span="6"><a-checkbox value="asset_site">资产站点监控更新</a-checkbox></a-col>
                  </a-row>
                </a-checkbox-group>
              </a-card>

              <!-- 2. 即时通讯推送配置 (2列) -->
              <a-row :gutter="16">
                <!-- 钉钉 -->
                <a-col :span="12">
                  <a-card title="💬 钉钉机器人" size="small" style="margin-bottom: 16px; border-radius: 6px; height: 180px;">
                    <template #extra>
                      <a-button type="link" size="small" @click="handleTestPush('dingding')" :loading="testPushLoading.dingding">测试发送</a-button>
                    </template>
                    <a-row :gutter="12">
                      <a-col :span="12">
                        <a-form-item label="Access Token" style="margin-bottom: 0;">
                          <a-input v-model:value="generalForm.dingding.access_token" placeholder="钉钉 Token" size="small" />
                        </a-form-item>
                      </a-col>
                      <a-col :span="12">
                        <a-form-item label="Secret (加签)" style="margin-bottom: 0;">
                          <a-input-password v-model:value="generalForm.dingding.secret" placeholder="钉钉 Secret" size="small" />
                        </a-form-item>
                      </a-col>
                    </a-row>
                  </a-card>
                </a-col>

                <!-- 飞书 -->
                <a-col :span="12">
                  <a-card title="🕊️ 飞书机器人" size="small" style="margin-bottom: 16px; border-radius: 6px; height: 180px;">
                    <template #extra>
                      <a-button type="link" size="small" @click="handleTestPush('feishu')" :loading="testPushLoading.feishu">测试发送</a-button>
                    </template>
                    <a-form-item label="Webhook URL" style="margin-bottom: 8px;">
                      <a-input v-model:value="generalForm.feishu.webhook_url" placeholder="飞书 Webhook 地址" size="small" />
                    </a-form-item>
                    <a-form-item label="Secret (加签)" style="margin-bottom: 0;">
                      <a-input-password v-model:value="generalForm.feishu.secret" placeholder="飞书 Secret" size="small" />
                    </a-form-item>
                  </a-card>
                </a-col>

                <!-- 企业微信 -->
                <a-col :span="12">
                  <a-card title="🏢 企业微信机器人" size="small" style="margin-bottom: 16px; border-radius: 6px; height: 180px;">
                    <template #extra>
                      <a-button type="link" size="small" @click="handleTestPush('wxwork')" :loading="testPushLoading.wxwork">测试发送</a-button>
                    </template>
                    <a-form-item label="Webhook URL" style="margin-bottom: 0;">
                      <a-input v-model:value="generalForm.wxwork.webhook_url" placeholder="企微 Webhook 地址" size="small" />
                    </a-form-item>
                  </a-card>
                </a-col>

                <!-- Telegram -->
                <a-col :span="12">
                  <a-card title="✈️ Telegram 机器人" size="small" style="margin-bottom: 16px; border-radius: 6px; height: 180px;">
                    <template #extra>
                      <a-button type="link" size="small" @click="handleTestPush('telegram')" :loading="testPushLoading.telegram">测试发送</a-button>
                    </template>
                    <a-row :gutter="12">
                      <a-col :span="12">
                        <a-form-item label="Bot Token" style="margin-bottom: 0;">
                          <a-input v-model:value="generalForm.telegram.bot_token" placeholder="Bot Token" size="small" />
                        </a-form-item>
                      </a-col>
                      <a-col :span="12">
                        <a-form-item label="Chat ID" style="margin-bottom: 0;">
                          <a-input v-model:value="generalForm.telegram.chat_id" placeholder="接收方 Chat ID" size="small" />
                        </a-form-item>
                      </a-col>
                    </a-row>
                  </a-card>
                </a-col>
              </a-row>

              <!-- 3. Webhook & Email (较复杂的配置放下方) -->
              <a-row :gutter="16">
                <!-- 全局 Webhook -->
                <a-col :span="12">
                  <a-card title="🔗 系统全局 Webhook 回调" size="small" style="margin-bottom: 16px; border-radius: 6px; height: 260px;">
                    <template #extra>
                      <a-button type="link" size="small" @click="handleTestPush('webhook')" :loading="testPushLoading.webhook">测试发送</a-button>
                    </template>
                    <a-form-item label="回调 POST URL" style="margin-bottom: 12px;">
                      <a-input v-model:value="generalForm.webhook_url" placeholder="接收 JSON 数据的接口 URL" size="small" />
                    </a-form-item>
                    <a-form-item style="margin-bottom: 0;">
                      <template #label>
                        <span>身份校验 Token</span>
                        <a-tooltip title="配置后，系统调用全局Webhook时会在HTTP请求头中添加 Token: 配置值。"><info-circle-outlined class="setting-help-icon" /></a-tooltip>
                      </template>
                      <a-input v-model:value="generalForm.webhook_token" placeholder="校验身份的 Token" size="small" />
                    </a-form-item>
                  </a-card>
                </a-col>

                <!-- SMTP 邮件 -->
                <a-col :span="12">
                  <a-card title="✉️ SMTP 邮件推送" size="small" style="margin-bottom: 16px; border-radius: 6px; height: 260px;">
                    <template #extra>
                      <a-button type="link" size="small" @click="handleTestPush('email')" :loading="testPushLoading.email">测试发送</a-button>
                    </template>
                    <a-row :gutter="12">
                      <a-col :span="16">
                        <a-form-item label="SMTP 主机" style="margin-bottom: 8px;">
                          <a-input v-model:value="generalForm.email.host" placeholder="smtp.qq.com" size="small" />
                        </a-form-item>
                      </a-col>
                      <a-col :span="8">
                        <a-form-item label="端口" style="margin-bottom: 8px;">
                          <a-input-number v-model:value="generalForm.email.port" style="width: 100%;" size="small" />
                        </a-form-item>
                      </a-col>
                      <a-col :span="12">
                        <a-form-item label="发件人 (Username)" style="margin-bottom: 8px;">
                          <a-input v-model:value="generalForm.email.username" placeholder="发信账号" size="small" />
                        </a-form-item>
                      </a-col>
                      <a-col :span="12">
                        <a-form-item label="授权码 (Password)" style="margin-bottom: 8px;">
                          <a-input-password v-model:value="generalForm.email.password" placeholder="授权密码" size="small" />
                        </a-form-item>
                      </a-col>
                      <a-col :span="24">
                        <a-form-item label="收件人 (To, 多个用逗号分隔)" style="margin-bottom: 0;">
                          <a-input v-model:value="generalForm.email.to" placeholder="receiver@test.com" size="small" />
                        </a-form-item>
                      </a-col>
                    </a-row>
                  </a-card>
                </a-col>
              </a-row>

            </a-form>
          </a-spin>
        </div>
      </a-tab-pane>

      <!-- 代理设置 Tab -->
      <a-tab-pane key="proxy" tab="代理设置" force-render>
        <div style="max-width: 1000px; padding-bottom: 40px;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px;">
            <span style="color: #888;">分别配置系统 HTTP 请求、GitHub API、扫描引擎命令行工具和企业资产查询的代理。Agent 调用工具库二进制时的代理请在「工具库」中按工具单独设置。</span>
            <a-button type="primary" style="background-color: #52c41a; border-color: #52c41a;" @click="saveProxyConfig" :loading="generalSaveLoading" :disabled="generalLoading">保存代理设置</a-button>
          </div>
          <a-spin :spinning="generalLoading">
            <a-form layout="vertical">
              <a-alert type="info" show-icon message="除 Nmap 原生代理外，支持 http:// 和 https:// 地址。容器内请填写容器可访问的代理地址；127.0.0.1 指向当前容器。保存后配置缓存最多约 30 秒刷新，已启动的外部工具需等待下次执行。" style="margin-bottom: 16px;" />
              <a-card title="系统通用代理" size="small" style="margin-bottom: 16px; border-radius: 6px;">
                <a-form-item label="HTTP/HTTPS 代理地址" style="margin-bottom: 8px;">
                  <a-input v-model:value="generalForm.proxy_url" allow-clear placeholder="留空表示直连，例如：http://用户名:密码@代理IP:端口" />
                </a-form-item>
                <!-- 01：对应后端 http_req 默认代理；专用入口及独立网络客户端另行配置。 -->
                <div style="color: #999; font-size: 12px; line-height: 1.8;">
                  负责：站点 HTTP 探测与抓取、网页与 URL 爬虫、文件泄露检测、Host 碰撞、搜索引擎、FOFA、使用系统请求封装的域名收集插件、官方 CVE 情报，以及使用该封装的消息推送和 Webhook。
                  不负责：GitHub 专用请求、企业查询、外部命令、截图浏览器和独立套接字请求。
                </div>
              </a-card>
              <a-card title="GitHub 请求代理" size="small" style="margin-bottom: 16px; border-radius: 6px;">
                <a-form-item label="GitHub API 代理地址" style="margin-bottom: 8px;">
                  <a-input v-model:value="generalForm.github_proxy_url" allow-clear placeholder="留空表示 GitHub 请求直连" />
                </a-form-item>
                <!-- 02：对应 github_http_req；官方 CVE 情报源继续使用系统通用代理。 -->
                <div style="color: #999; font-size: 12px; line-height: 1.8;">负责：GitHub 代码搜索、代码文件与提交信息获取、CVE 仓库监控、工具库发布监控、用户动态监控和 Token 状态检查。留空时 GitHub 请求直连，不继承系统通用代理或环境变量代理。官方 CVE 情报查询仍使用系统通用代理。</div>
              </a-card>
              <a-card title="外部命令行代理" size="small" style="margin-bottom: 16px; border-radius: 6px;">
                <a-form-item label="WIH / Nuclei 代理地址" style="margin-bottom: 12px;">
                  <a-input v-model:value="generalForm.external_command_proxy_url" allow-clear placeholder="留空表示 WIH / Nuclei 不传入代理参数" />
                </a-form-item>
                <a-form-item label="Nmap 原生代理地址（仅部分连接）" style="margin-bottom: 12px;">
                  <a-input v-model:value="generalForm.nmap_proxy_url" allow-clear placeholder="无认证代理，例如：http://代理IP:端口 或 socks4://代理IP:端口" />
                </a-form-item>
                <!-- 03：逐项说明工具原生代理能力，避免把配置存在误认为全部网络流量已代理。 -->
                <a-descriptions bordered size="small" :column="1">
                  <a-descriptions-item label="WebInfoHunter（WIH）">通过 --proxy 传入，用于工具支持代理的网页和 JS 抓取。</a-descriptions-item>
                  <a-descriptions-item label="Nuclei">通过 -proxy 传入，用于引擎支持代理的扫描连接；模板更新及引擎内部请求不在该参数的完整覆盖范围。</a-descriptions-item>
                  <a-descriptions-item label="MassDNS">外部 DNS 解析工具。当前直接向配置的解析器发送 UDP 请求，无 HTTP/SOCKS 原生代理参数；完整代理需要支持 UDP 的网络层转发。</a-descriptions-item>
                  <a-descriptions-item label="Nmap">使用上方独立地址，通过 --proxies 传入，仅用于原生支持的版本识别和 NSE 连接。只支持无认证 HTTP/SOCKS4；不支持 HTTPS、SOCKS5 代理及用户名密码认证。端口扫描、主机探活、OS 识别和目标 DNS 解析仍使用容器网络出口，且原生代理不完整支持 SSL 连接。</a-descriptions-item>
                </a-descriptions>
                <a-alert type="warning" show-icon message="此处按工具原生能力配置：设置 Nmap 代理不会改变端口扫描、探活和 OS 识别的出口；MassDNS 的 UDP DNS 请求仍直连。" style="margin-top: 12px;" />
              </a-card>
              <a-card title="企业资产查询专用代理（风鸟与 ICP）" size="small" style="margin-bottom: 16px; border-radius: 6px;">
                <a-form-item label="企业查询代理地址" style="margin-bottom: 8px;">
                  <a-input v-model:value="generalForm.company_query_proxy_url" allow-clear placeholder="留空表示直连，例如：http://用户名:密码@代理IP:端口" />
                </a-form-item>
                <!-- 04：企业数据源独立请求；代理经任务参数传给 ICP 服务。 -->
                <div style="color: #999; font-size: 12px; line-height: 1.8;">只影响侧边栏“企业资产查询”中的风鸟和 ICP 备案请求。ICP 代理用于服务向上游查询，本机到 ICP 服务的内部调用不使用该代理。</div>
              </a-card>
            </a-form>
          </a-spin>
        </div>
      </a-tab-pane>

      <!-- 高级扫描与环境配置 Tab -->
      <a-tab-pane key="system_general" tab="高级扫描与环境配置" force-render>
        <div style="max-width: 1000px; padding-bottom: 40px;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px;">
            <span style="color: #888;">
              此处的配置项用于全局端口与扫描字典。底部只读展示系统底层关键连接。
            </span>
            <a-button type="primary" style="background-color: #52c41a; border-color: #52c41a;" @click="saveGeneralConfig" :loading="generalSaveLoading">
              保存高级配置
            </a-button>
          </div>
          <a-spin :spinning="generalLoading">
            <a-form layout="vertical">
              <a-row :gutter="24">
                <a-col :span="12">
                  <a-form-item>
                    <template #label>
                      <span>WEB常用端口列表</span>
                      <a-tooltip title="仅作为底层端口扫描在未显式传入端口时的默认值，以英文逗号分隔。当前主要任务页的测试/Top100/自定义端口优先使用port_*.txt字典。"><info-circle-outlined class="setting-help-icon" /></a-tooltip>
                    </template>
                    <a-input v-model:value="generalForm.port_top_10" placeholder="以英文逗号分隔" />
                  </a-form-item>
                </a-col>
              </a-row>

              <a-card title="WIH 信息提取规则" size="small" style="margin-bottom: 16px; border-radius: 6px;">
                <template #extra>
                  <div style="display: flex; align-items: center; gap: 10px;">
                    <a-button size="small" @click="openWihRuleEditor">编辑完整规则</a-button>
                    <a-tooltip title="只在任务策略启用“WIH调用”时生效；保存后由新执行的普通WIH任务和WIH监控任务读取，无需重启容器。">
                      <info-circle-outlined class="setting-help-icon" />
                    </a-tooltip>
                  </div>
                </template>
                <div v-for="group in wihRuleGroups" :key="group.name" style="margin-bottom: 14px;">
                  <div style="font-weight: 600; margin-bottom: 10px; color: rgba(0,0,0,.65);">{{ group.name }}</div>
                  <a-row :gutter="[16, 12]">
                    <a-col :xs="24" :sm="12" :lg="8" v-for="option in group.options" :key="option.key">
                      <div class="wih-rule-option">
                        <div style="display: flex; align-items: center; gap: 6px; min-width: 0;">
                          <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">{{ option.label }}</span>
                          <a-tooltip :title="option.description">
                            <info-circle-outlined class="setting-help-icon" />
                          </a-tooltip>
                        </div>
                        <a-switch v-model:checked="generalForm.wih_rule_config[option.key]" size="small" />
                      </div>
                    </a-col>
                  </a-row>
                </div>
                <div style="color: #999; font-size: 12px; line-height: 1.6;">
                  “接口与路径”开启后会增加JS接口、相对路径和前端路由结果；大型前端站点可能产生较多记录。
                </div>
              </a-card>

              <a-row :gutter="24">
                <a-col :span="12">
                  <a-form-item>
                    <template #label>
                      <span>文件泄露字典路径</span>
                      <a-tooltip title="容器内的绝对路径，用于新建任务的文件/目录泄露探测。自定义资产字典通常位于 /code/backend/app/dicts/文件名.txt。"><info-circle-outlined class="setting-help-icon" /></a-tooltip>
                    </template>
                    <a-input v-model:value="generalForm.file_leak_dict" placeholder="字典文件绝对路径" />
                  </a-form-item>
                </a-col>
                <a-col :span="12">
                  <a-form-item>
                    <template #label>
                      <span>域名爆破默认大字典路径</span>
                      <a-tooltip title="容器内的绝对路径，作为新建子域名爆破任务的默认大字典。自定义资产字典通常位于 /code/backend/app/dicts/文件名.txt。"><info-circle-outlined class="setting-help-icon" /></a-tooltip>
                    </template>
                    <a-input v-model:value="generalForm.domain_dict" placeholder="字典文件绝对路径" />
                  </a-form-item>
                </a-col>
              </a-row>

              <a-row :gutter="24">
                <a-col :span="12">
                  <a-form-item label="API 安全认证机制">
                    <a-switch v-model:checked="generalForm.auth" checked-children="开启" un-checked-children="关闭" disabled />
                    <span style="margin-left: 8px; color: rgba(0,0,0,.45);">服务器模式强制开启</span>
                  </a-form-item>
                </a-col>
                <a-col :span="12">
                  <a-form-item label="API Token (Swagger API Key)">
                    <a-input-password v-model:value="generalForm.api_key" placeholder="API KEY (不带 API 认证时无须配置)" />
                  </a-form-item>
                </a-col>
              </a-row>

              <a-form-item label="底层系统基础设施服务连接信息 (只读)">
                <div style="background: #fafafa; border: 1px solid #f0f0f0; border-radius: 4px; padding: 16px;">
                  <a-descriptions bordered size="small" :column="1">
                    <a-descriptions-item label="Celery 消息队列 (Broker URL)">
                      <code style="word-break: break-all;">{{ generalForm.celery_broker_url }}</code>
                    </a-descriptions-item>
                    <a-descriptions-item label="MongoDB 数据库 (URI)">
                      <code style="word-break: break-all;">{{ generalForm.mongo_url }}</code>
                    </a-descriptions-item>
                    <a-descriptions-item label="MongoDB 默认数据库名 (DB)">
                      <code>{{ generalForm.mongo_db }}</code>
                    </a-descriptions-item>
                    <a-descriptions-item label="GeoIP 城市位置库绝对路径">
                      <code style="word-break: break-all;">{{ generalForm.geoip_city }}</code>
                    </a-descriptions-item>
                    <a-descriptions-item label="GeoIP ASN数据绝对路径">
                      <code style="word-break: break-all;">{{ generalForm.geoip_asn }}</code>
                    </a-descriptions-item>
                  </a-descriptions>
                </div>
              </a-form-item>
            </a-form>
          </a-spin>
        </div>
      </a-tab-pane>
    </a-tabs>

    <a-modal
      v-model:open="wihRuleEditorVisible"
      title="编辑 WIH 完整规则 YAML"
      width="min(1000px, 94vw)"
      :footer="null"
      :destroyOnClose="true"
    >
      <a-alert
        type="warning"
        show-icon
        message="可增删改 rules 与 exclude_rules。保存前会校验YAML结构、重复ID、enabled与pattern类型；错误配置不会覆盖当前规则。"
        style="margin-bottom: 14px;"
      />
      <a-spin :spinning="wihRuleEditorLoading">
        <div class="wih-rule-editor">
          <codemirror
            v-model="wihRuleYaml"
            placeholder="正在加载 WIH 规则..."
            :style="{ height: '560px', fontSize: '13px' }"
            :autofocus="true"
            :indent-with-tab="true"
            :tab-size="2"
            :extensions="wihRuleEditorExtensions"
          />
        </div>
      </a-spin>
      <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 16px;">
        <a-button danger :loading="wihRuleEditorSaving" @click="resetWihRules">恢复默认规则</a-button>
        <div style="display: flex; gap: 10px;">
          <a-button @click="wihRuleEditorVisible = false">取消</a-button>
          <a-button type="primary" :loading="wihRuleEditorSaving" @click="saveWihRules">校验并保存</a-button>
        </div>
      </div>
    </a-modal>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, computed } from 'vue';
import { message, Modal } from 'ant-design-vue';
import { InfoCircleOutlined } from '@ant-design/icons-vue';
import { Codemirror } from 'vue-codemirror';
import { yaml } from '@codemirror/lang-yaml';
import request from '@/utils/request';

const activeKey = ref('dictionary');
const loading = ref(false);
const searchLoading = ref(false);
const submitLoading = ref(false);
const deleteLoading = ref(false);

const menuSearch = ref('');
const menuOpenKeys = ref([]);
const appendDrawerVisible = ref(false);
const searchDrawerVisible = ref(false);
const batchDeleteEntries = ref('');
const fileTargetType = ref('asset');
const dictionaryFileLoading = ref(false);
const createDictionaryVisible = ref(false);
const renameDictionaryVisible = ref(false);
const createDictionaryForm = reactive({ name: '', content: '' });
const renameDictionaryName = ref('');

import { watch } from 'vue';

const generalLoading = ref(false);
const generalSaveLoading = ref(false);
const wihRuleEditorVisible = ref(false);
const wihRuleEditorLoading = ref(false);
const wihRuleEditorSaving = ref(false);
const wihRuleYaml = ref('');
const wihRuleEditorExtensions = [yaml()];
const activePushPanels = ref(['dingding', 'feishu', 'wxwork', 'telegram', 'email', 'webhook']);

const testPushLoading = reactive({
  dingding: false,
  feishu: false,
  wxwork: false,
  telegram: false,
  email: false,
  webhook: false
});

const handleTestPush = async (type) => {
  let config = {};
  if (type === 'webhook') {
    config = {
      webhook_url: generalForm.value.webhook_url,
      webhook_token: generalForm.value.webhook_token
    };
  } else {
    config = generalForm.value[type];
  }
  
  testPushLoading[type] = true;
  try {
    const res = await request.post('/api/system_config/test_push', {
      push_type: type,
      config: config
    });
    
    if (res.code === 200) {
      message.success(res.message || '测试推送成功');
    } else {
      message.error(res.message || '测试推送失败');
    }
  } catch (error) {
    message.error('测试请求发生异常，请检查网络');
    console.error(error);
  } finally {
    testPushLoading[type] = false;
  }
};

const generalForm = ref({
  celery_broker_url: '',
  mongo_url: '',
  mongo_db: '',
  geoip_city: '',
  geoip_asn: '',
  
  fofa_key: '',
  fofa_url: '',
  fofa_max_page: 5,
  fofa_page_size: 2000,
  github_token: '',
  riskbird_enabled: false,
  riskbird_token: '',
  company_query_proxy_url: '',
  external_command_proxy_url: '',
  nmap_proxy_url: '',
  github_proxy_url: '',
  so_search_cookie: '',
  bing_search_cookie: '',
  search_engine_user_agent: '',
  so_search_query_templates: '',
  bing_search_query_templates: '',
  
  proxy_url: '',
  port_top_10: '',
  domain_brute_concurrent: 100,
  alt_dns_concurrent: 100,
  
  file_leak_dict: '',
  domain_dict: '',
  
  auth: false,
  api_key: '',
  
  webhook_url: '',
  webhook_token: '',
  
  dingding: { secret: '', access_token: '' },
  feishu: { webhook_url: '', secret: '' },
  wxwork: { webhook_url: '' },
  telegram: { bot_token: '', chat_id: '' },
  email: { host: '', port: 465, username: '', password: '', to: '' },
  wih_rule_config: {},
  wih_rule_options: [],
  push_options: ['task_complete', 'github_leak', 'github_cve', 'github_tools', 'github_hackers', 'asset_site']
});

const wihRuleGroups = computed(() => {
  const groups = new Map();
  for (const option of generalForm.value.wih_rule_options || []) {
    const name = option.group || '其他规则';
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push(option);
  }
  return Array.from(groups, ([name, options]) => ({ name, options }));
});

const syncWihRuleState = (data = {}) => {
  generalForm.value.wih_rule_config = { ...(data.values || {}) };
  generalForm.value.wih_rule_options = data.options || generalForm.value.wih_rule_options || [];
  if (typeof data.content === 'string') wihRuleYaml.value = data.content;
};

const openWihRuleEditor = async () => {
  wihRuleEditorVisible.value = true;
  wihRuleEditorLoading.value = true;
  try {
    const res = await request.get('/api/system_config/wih_rules');
    if (res.code !== 200) throw new Error(res.message || '读取WIH规则失败');
    syncWihRuleState(res.data);
  } catch (error) {
    message.error(error.message || '读取WIH规则失败');
    wihRuleEditorVisible.value = false;
  } finally {
    wihRuleEditorLoading.value = false;
  }
};

const saveWihRules = async () => {
  if (!wihRuleYaml.value.trim()) {
    message.warning('WIH规则YAML不能为空');
    return;
  }
  wihRuleEditorSaving.value = true;
  try {
    const res = await request.post('/api/system_config/wih_rules', {
      content: wihRuleYaml.value
    });
    if (res.code !== 200) throw new Error(res.message || '保存WIH规则失败');
    await fetchGeneralConfig();
    wihRuleYaml.value = res.data?.content || wihRuleYaml.value;
    message.success(res.message || 'WIH规则保存成功');
    wihRuleEditorVisible.value = false;
  } catch (error) {
    message.error(error.message || '保存WIH规则失败');
  } finally {
    wihRuleEditorSaving.value = false;
  }
};

const resetWihRules = () => {
  Modal.confirm({
    title: '确认恢复WIH默认规则',
    content: '自定义增加、删除或修改的WIH规则将被系统内置规则替换，此操作无法撤销。',
    okText: '恢复默认',
    okType: 'danger',
    cancelText: '取消',
    async onOk() {
      wihRuleEditorSaving.value = true;
      try {
        const res = await request.post('/api/system_config/wih_rules/reset');
        if (res.code !== 200) throw new Error(res.message || '恢复默认规则失败');
        syncWihRuleState(res.data);
        message.success(res.message || 'WIH规则已恢复默认');
      } catch (error) {
        message.error(error.message || '恢复默认规则失败');
        throw error;
      } finally {
        wihRuleEditorSaving.value = false;
      }
    }
  });
};

const fetchGeneralConfig = async () => {
  generalLoading.value = true;
  try {
    const res = await request.get('/api/system_config/general');
    if (res.code === 200) {
      const { query_plugin_config, mcp_config, agent_config, agent_ready, ...systemConfig } = res.data;
      // 插件配置与模型配置由各自页面管理，系统设置不持有其可保存副本，避免误提交触发校验失败。
      generalForm.value = {
        ...generalForm.value,
        ...systemConfig,
        dingding: { ...generalForm.value.dingding, ...(res.data.dingding || {}) },
        feishu: { ...generalForm.value.feishu, ...(res.data.feishu || {}) },
        wxwork: { ...generalForm.value.wxwork, ...(res.data.wxwork || {}) },
        telegram: { ...generalForm.value.telegram, ...(res.data.telegram || {}) },
        email: { ...generalForm.value.email, ...(res.data.email || {}) },
        wih_rule_config: {
          ...generalForm.value.wih_rule_config,
          ...(res.data.wih_rule_config || {})
        },
        wih_rule_options: res.data.wih_rule_options || []
      };
    } else {
      message.error(res.message || '获取常规全局配置失败');
    }
  } catch (error) {
    message.error('请求常规全局配置出错');
    console.error(error);
  } finally {
    generalLoading.value = false;
  }
};

const saveGeneralConfig = async () => {
  generalSaveLoading.value = true;
  try {
    const { query_plugin_config, mcp_config, ...payload } = generalForm.value;
    const res = await request.post('/api/system_config/general', payload);
    if (res.code === 200) {
      message.success('系统全局配置保存成功！');
    } else {
      message.error(res.message || '保存常规全局配置失败');
    }
  } catch (error) {
    message.error('请求保存全局配置出错');
    console.error(error);
  } finally {
    generalSaveLoading.value = false;
  }
};

const saveProxyConfig = async () => {
  generalSaveLoading.value = true;
  try {
    const { proxy_url, github_proxy_url, external_command_proxy_url, nmap_proxy_url, company_query_proxy_url } = generalForm.value;
    const res = await request.post('/api/system_config/general', {
      proxy_url, github_proxy_url, external_command_proxy_url, nmap_proxy_url, company_query_proxy_url
    });
    if (res.code === 200) {
      message.success('代理设置保存成功');
    } else {
      message.error(res.message || '代理设置保存失败');
    }
  } catch (error) {
    message.error('请求保存代理设置出错');
    console.error(error);
  } finally {
    generalSaveLoading.value = false;
  }
};

const dictList = ref([]);
const selectedDict = ref(null);
const bruteLoading = ref(false);
const bruteDictList = ref([]);  // [{name, size}, ...]

// ======================= 字典元数据配置 =======================
const ASSET_DICT_META = {
  'domain_2w.txt':       { label: '子域名爆破主字典 (2万)', group: '📍 子域名发现模块调用' },
  'altdnsdict.txt':      { label: '子域名智能生成辅助词',   group: '📍 子域名发现模块调用' },
  'dnsserver.txt':       { label: 'DNS 解析服务器列表',     group: '📍 子域名发现模块调用' },
  'file_top_200.txt':    { label: 'Top 200 路径字典',       group: '📍 目录与文件泄露扫描调用' },
  'file_top_2000.txt':   { label: 'Top 2000 路径字典',      group: '📍 目录与文件泄露扫描调用' },
  'file_test.txt':       { label: '测试路径字典',           group: '📍 目录与文件泄露扫描调用' },
  'port_top100.txt':     { label: '常用 100 端口',          group: '📍 端口扫描策略调用' },
  'port_top1000.txt':    { label: '常用 1000 端口',         group: '📍 端口扫描策略调用' },
  'port_custom.txt':     { label: '自定义端口',             group: '📍 端口扫描策略调用' },
  'port_all.txt':        { label: '全端口 (1-65535)',       group: '📍 端口扫描策略调用' },
  'port_test.txt':       { label: '测试端口',               group: '📍 端口扫描策略调用' },
  'blackdomain.txt':     { label: '根域名爆破拦截字典',     group: '🛡️ 系统全局黑名单拦截' },
  'black_asset_site.txt':{ label: '恶意/干扰站点拦截字典',  group: '🛡️ 系统全局黑名单拦截' },
  'blackhexie.txt':      { label: '敏感词汇过滤字典',       group: '🛡️ 系统全局黑名单拦截' },
};

// 资产字典按调用方/使用地点分组
const assetMenuGroups = computed(() => {
  const groups = { '📍 子域名发现模块调用': [], '📍 目录与文件泄露扫描调用': [], '📍 端口扫描策略调用': [], '🛡️ 系统全局黑名单拦截': [], '其他（未分类调用）': [] };
  dictList.value.forEach(dict => {
    const meta = ASSET_DICT_META[dict.name];
    const g = meta ? meta.group : '其他（未分类调用）';
    if (!groups[g]) groups[g] = [];
    // 覆盖默认的 name 为更友好的 label，如果没有则显示原名
    groups[g].push({
      ...dict,
      title: meta ? meta.label : dict.name
    });
  });
  return groups;
});

// 弱口令字典：按服务名分组（提取 username_ssh.txt → SSH）
const bruteSvcGroups = computed(() => {
  const groups = {};
  const SVC_LABEL = {
    ssh: 'SSH', ftp: 'FTP', mysql: 'MySQL', redis: 'Redis', mongodb: 'MongoDB',
    postgresql: 'PostgreSQL', sqlserver: 'SQL Server', rdp: 'RDP',
    tomcat: 'Tomcat', jenkins: 'Jenkins', gitlab: 'GitLab', grafana: 'Grafana',
    harbor: 'Harbor', nexus: 'Nexus', nacos: 'Nacos', apisix: 'APISIX',
    activemq: 'ActiveMQ', openfire: 'OpenFire', manageiq: 'ManageIQ',
    shiro: 'Shiro Key', imap: 'IMAP', pop3: 'POP3', smtp: 'SMTP',
    exchange: 'Exchange', csts: 'CSTS', clickhouse: 'ClickHouse',
    'alibaba-druid': 'Alibaba Druid'
  };
  bruteDictList.value.forEach(item => {
    const m = item.name.match(/^(?:username|password)_(.+)\.txt$/);
    if (!m) {
      if (!groups['自定义与通用']) groups['自定义与通用'] = [];
      groups['自定义与通用'].push(item);
      return;
    }
    const svcKey = m[1];
    const svc = SVC_LABEL[svcKey] || svcKey.toUpperCase();
    if (!groups[svc]) groups[svc] = [];
    // username_* 排前面
    if (item.name.startsWith('username_')) groups[svc].unshift(item);
    else groups[svc].push(item);
  });
  return groups;
});

const treeData = computed(() => {
  const data = [];
  // 资产字典分组
  Object.entries(assetMenuGroups.value).forEach(([group, items]) => {
    if (items.length) {
      const children = items.map(item => {
        const friendly = item.title && item.title !== item.name ? item.title : item.name;
        return {
          mainTitle: friendly,
          subTitle: item.name,
          key: `asset__${item.name}`,
          builtin: Boolean(item.builtin),
        };
      });
      data.push({ title: group, key: `group_asset_${group}`, selectable: false, children });
    }
  });
  // 弱口令字典分组（将所有协议合并到一个大组，极大提升简洁度）
  const npocChildren = [];
  Object.entries(bruteSvcGroups.value).forEach(([svc, items]) => {
    if (items.length) {
      items.forEach(item => {
        // 自动将 username_/password_ 翻译为友好的中文前缀
        let friendlyPrefix = '';
        if (item.name.startsWith('username_')) friendlyPrefix = '账号字典';
        else if (item.name.startsWith('password_')) friendlyPrefix = '密码字典';
        else if (item.name.includes('common_')) friendlyPrefix = '通用弱口令';
        
        npocChildren.push({
          mainTitle: `[${svc}] ${friendlyPrefix || item.name}`,
          subTitle: item.name,
          key: `brute__${item.name}`,
          builtin: Boolean(item.builtin),
        });
      });
    }
  });
  if (npocChildren.length > 0) {
    data.push({ title: '🔑 NPoC 弱口令爆破', key: 'group_brute_all', selectable: false, children: npocChildren });
  }
  return data;
});

const filteredTreeData = computed(() => {
  if (!menuSearch.value.trim()) return treeData.value;
  const kw = menuSearch.value.toLowerCase();
  return treeData.value.map(group => {
    const matchedChildren = group.children.filter(c => 
      (c.mainTitle && c.mainTitle.toLowerCase().includes(kw)) || 
      (c.subTitle && c.subTitle.toLowerCase().includes(kw))
    );
    return { ...group, children: matchedChildren };
  }).filter(group => group.children.length > 0);
});

watch(treeData, (newVal) => {
  if (menuOpenKeys.value.length === 0 && newVal.length > 0) {
    menuOpenKeys.value = newVal.map(g => g.key);
  }
}, { immediate: true });

const handleUnifiedMenuSelect = ({ key }) => {
  handleUnifiedSelect([key]);
};

const handleAppendAndClose = async () => {
  await handleAppend();
  appendDrawerVisible.value = false;
};

const handleDeleteBatchCustom = async () => {
  newEntries.value = batchDeleteEntries.value;
  await handleDeleteBatch();
  batchDeleteEntries.value = '';
};

// 统一字典选择状态
const unifiedSelectedKeys = ref([]);
const unifiedSelectedType = ref('');  // 'asset' | 'brute'
const unifiedSelectedName = ref('');
const unifiedSelectedDesc = ref('');
const unifiedSelectedBuiltin = ref(true);

const handleUnifiedSelect = (selectedKeys, info) => {
  console.log('handleUnifiedSelect called', selectedKeys, info);
  const key = Array.isArray(selectedKeys) ? selectedKeys[0] : selectedKeys;
  console.log('selected key resolved', key);
  unifiedSelectedKeys.value = [key];
  searchKeyword.value = '';
  searchResult.value = null;
  newEntries.value = '';
  previewContent.value = '';
  totalLines.value = 0;
  if (key && key.startsWith('asset__')) {
    const name = key.slice(7);
    const item = dictList.value.find(dict => dict.name === name);
    unifiedSelectedType.value = 'asset';
    unifiedSelectedName.value = name;
    unifiedSelectedBuiltin.value = Boolean(item?.builtin);
    unifiedSelectedDesc.value = ASSET_DICT_META[name] ? ASSET_DICT_META[name].label : '自定义资产字典（需在对应扫描配置中引用后生效）';
    fileTargetType.value = 'asset';
    selectedDict.value = name;
    fetchPreview(name);
  } else if (key && key.startsWith('brute__')) {
    const name = key.slice(7);
    const item = bruteDictList.value.find(dict => dict.name === name);
    unifiedSelectedType.value = 'brute';
    unifiedSelectedName.value = name;
    unifiedSelectedBuiltin.value = Boolean(item?.builtin);
    unifiedSelectedDesc.value = name.startsWith('username_') ? '账号字典（用于弱口令爆破）' : name.startsWith('password_') ? '密码字典（用于弱口令爆破）' : unifiedSelectedBuiltin.value ? '内置通用弱口令字典' : '自定义弱口令字典（需被对应插件引用后生效）';
    fileTargetType.value = 'brute';
    selectedDict.value = name;
    fetchPreview(name);
  } else {
    unifiedSelectedType.value = '';
    unifiedSelectedName.value = '';
    unifiedSelectedDesc.value = '';
    unifiedSelectedBuiltin.value = true;
    selectedDict.value = null;
  }
};

const previewContent = ref('');
const totalLines = ref(0);
const previewLimit = ref(500);

const searchKeyword = ref('');
const searchResult = ref(null);

const newEntries = ref('');

// 根据当前选中类型返回 API 前缀
const dictApiBase = computed(() =>
  unifiedSelectedType.value === 'brute' ? '/api/brute_dict' : '/api/dictionary'
);

const getDictApiBase = (type) => type === 'brute' ? '/api/brute_dict' : '/api/dictionary';

const normalizeDictionaryName = (name) => {
  const value = String(name || '').trim();
  if (!value) return '';
  return value.toLowerCase().endsWith('.txt') ? `${value.slice(0, -4)}.txt` : `${value}.txt`;
};

const refreshDictionaryLists = async () => {
  await Promise.all([fetchDictList(), fetchBruteDictList()]);
};

const selectDictionaryFile = (type, name) => {
  handleUnifiedSelect([`${type}__${name}`]);
};

const openCreateDictionary = () => {
  Object.assign(createDictionaryForm, { name: '', content: '' });
  createDictionaryVisible.value = true;
};

const handleCreateDictionary = async () => {
  const name = normalizeDictionaryName(createDictionaryForm.name);
  if (!name) {
    message.warning('请输入字典文件名');
    return;
  }
  dictionaryFileLoading.value = true;
  try {
    const type = fileTargetType.value;
    const res = await request.post(`${getDictApiBase(type)}/file/create`, {
      name,
      content: createDictionaryForm.content
    });
    if (res.code === 200) {
      await refreshDictionaryLists();
      selectDictionaryFile(type, res.data.name);
      createDictionaryVisible.value = false;
      message.success(res.message || '字典文件创建成功');
    } else {
      message.error(res.message || '字典文件创建失败');
    }
  } catch (error) {
    message.error('请求异常，字典文件创建失败');
  } finally {
    dictionaryFileLoading.value = false;
  }
};

const handleDictionaryUpload = async ({ file, onSuccess, onError }) => {
  const type = fileTargetType.value;
  const formData = new FormData();
  formData.append('file', file);
  dictionaryFileLoading.value = true;
  try {
    const res = await request.post(`${getDictApiBase(type)}/file/upload`, formData);
    if (res.code !== 200) throw new Error(res.message || '字典文件上传失败');
    await refreshDictionaryLists();
    selectDictionaryFile(type, res.data.name);
    message.success(res.message || '字典文件上传成功');
    onSuccess?.(res, file);
  } catch (error) {
    message.error(error.message || '字典文件上传失败');
    onError?.(error);
  } finally {
    dictionaryFileLoading.value = false;
  }
};

const openRenameDictionary = () => {
  renameDictionaryName.value = unifiedSelectedName.value;
  renameDictionaryVisible.value = true;
};

const handleRenameDictionary = async () => {
  const newName = normalizeDictionaryName(renameDictionaryName.value);
  if (!newName || !selectedDict.value) {
    message.warning('请输入新字典文件名');
    return;
  }
  dictionaryFileLoading.value = true;
  try {
    const type = unifiedSelectedType.value;
    const res = await request.post(`${getDictApiBase(type)}/file/rename`, {
      old_name: selectedDict.value,
      new_name: newName
    });
    if (res.code === 200) {
      await refreshDictionaryLists();
      selectDictionaryFile(type, res.data.name);
      renameDictionaryVisible.value = false;
      message.success(res.message || '字典文件重命名成功');
    } else {
      message.error(res.message || '字典文件重命名失败');
    }
  } catch (error) {
    message.error('请求异常，字典文件重命名失败');
  } finally {
    dictionaryFileLoading.value = false;
  }
};

const handleDeleteDictionaryFile = async () => {
  if (!selectedDict.value || unifiedSelectedBuiltin.value) return;
  dictionaryFileLoading.value = true;
  try {
    const res = await request.post(`${getDictApiBase(unifiedSelectedType.value)}/file/delete`, {
      name: selectedDict.value
    });
    if (res.code === 200) {
      unifiedSelectedKeys.value = [];
      handleUnifiedSelect([]);
      appendDrawerVisible.value = false;
      searchDrawerVisible.value = false;
      await refreshDictionaryLists();
      message.success(res.message || '字典文件删除成功');
    } else {
      message.error(res.message || '字典文件删除失败');
    }
  } catch (error) {
    message.error('请求异常，字典文件删除失败');
  } finally {
    dictionaryFileLoading.value = false;
  }
};

// 获取字典列表
const fetchDictList = async () => {
  loading.value = true;
  try {
    const res = await request.get('/api/dictionary/list');
    if (res.code === 200) {
      dictList.value = res.data || [];
    } else {
      message.error(res.message || '获取字典列表失败');
    }
  } catch (error) {
    message.error('请求字典列表出错');
    console.error(error);
  } finally {
    loading.value = false;
  }
};

// 获取预览（自动路由到对应 API）
const fetchPreview = async (name) => {
  if (!name) return;
  loading.value = true;
  try {
    const res = await request.get(`${dictApiBase.value}/preview`, {
      params: { name, limit: previewLimit.value }
    });
    if (res.code === 200) {
      previewContent.value = res.data.lines.join('\n');
      totalLines.value = res.data.total;
    } else {
      message.error(res.message || '获取预览失败');
    }
  } catch (error) {
    message.error('请求预览内容出错');
    console.error(error);
  } finally {
    loading.value = false;
  }
};

// 搜索功能（自动路由）
const handleSearch = async () => {
  if (!searchKeyword.value.trim()) {
    message.warning('请输入搜索关键词');
    return;
  }
  searchLoading.value = true;
  try {
    const res = await request.get(`${dictApiBase.value}/search`, {
      params: { name: selectedDict.value, keyword: searchKeyword.value }
    });
    if (res.code === 200) {
      searchResult.value = res.data.matches;
      if (res.data.matches.length > 0) {
        message.success(`找到 ${res.data.matches.length} 条匹配项！`);
      } else {
        message.info('未找到包含该关键词的条目。');
      }
    } else {
      message.error(res.message || '搜索失败');
    }
  } catch (error) {
    message.error('请求搜索出错');
    console.error(error);
  } finally {
    searchLoading.value = false;
  }
};

// 追加条目（自动路由）
const handleAppend = async () => {
  if (!newEntries.value.trim()) return;
  
  // 智能格式校验（阻断无效输入）
  const lines = newEntries.value.split('\n').map(s => s.trim()).filter(s => s);
  if (selectedDict.value && selectedDict.value.startsWith('port_')) {
    const invalidPorts = lines.filter(p => !/^\d+$/.test(p) || parseInt(p) < 1 || parseInt(p) > 65535);
    if (invalidPorts.length > 0) {
      message.error(`校验失败：包含无效端口号 (如 ${invalidPorts[0]})，请输入 1-65535 之间的纯数字`);
      return;
    }
  } else if (selectedDict.value && selectedDict.value.includes('domain')) {
    const invalidDomains = lines.filter(d => /[\s,;!@#%^&*()<>{}\[\]]/.test(d));
    if (invalidDomains.length > 0) {
       message.error(`校验失败：子域名字典包含非法字符 (如空格或特殊符号)`);
       return;
    }
  }

  submitLoading.value = true;
  try {
    const res = await request.post(`${dictApiBase.value}/append`, {
      name: selectedDict.value,
      content: newEntries.value
    });
    if (res.code === 200) {
      message.success(`保存成功！共提交 ${res.data.total_submitted} 项，实际追加新条目 ${res.data.added} 项。`);
      newEntries.value = '';
      fetchDictList();
      fetchBruteDictList();
      fetchPreview(selectedDict.value);
    } else {
      message.error(res.message || '保存失败');
    }
  } catch (error) {
    message.error('请求保存出错');
    console.error(error);
  } finally {
    submitLoading.value = false;
  }
};

// 批量删除
const handleDeleteBatch = async () => {
  if (!newEntries.value.trim()) return;
  await deleteEntries(newEntries.value);
};

// 单条删除
const handleDeleteSingle = async (item) => {
  if (!item) return;
  await deleteEntries(item);
  if (searchResult.value) {
    searchResult.value = searchResult.value.filter(x => x !== item);
  }
};

// 公共删除逻辑（自动路由）
const deleteEntries = async (content) => {
  deleteLoading.value = true;
  try {
    const res = await request.post(`${dictApiBase.value}/delete_entries`, {
      name: selectedDict.value,
      content: content
    });
    if (res.code === 200) {
      message.success(`删除成功！尝试删除 ${res.data.total_submitted} 项，实际成功删除 ${res.data.deleted} 项。`);
      newEntries.value = '';
      fetchDictList();
      fetchBruteDictList();
      fetchPreview(selectedDict.value);
    } else {
      message.error(res.message || '删除失败');
    }
  } catch (error) {
    message.error('请求删除出错');
    console.error(error);
  } finally {
    deleteLoading.value = false;
  }
};

// ======================= CDN 管理逻辑 =======================
const cdnList = ref([]);
const cdnLoading = ref(false);
const cdnSaveLoading = ref(false);

const cdnColumns = [
  { title: '名称', dataIndex: 'name', key: 'name', width: '20%' },
  { title: 'CNAME域名', dataIndex: 'cname_domain', key: 'cname_domain', width: '35%' },
  { title: 'IP网段', dataIndex: 'ip_cidr', key: 'ip_cidr', width: '30%' },
  { title: '操作', key: 'action', width: '15%' }
];

const cdnModalVisible = ref(false);
const isEditingCdn = ref(false);
const currentEditIndex = ref(-1);
const currentCdnForm = ref({ name: '', cnameText: '', ipText: '' });

// 拉取 CDN 列表
const fetchCdnList = async () => {
  cdnLoading.value = true;
  try {
    const res = await request.get('/api/cdn_dict/list');
    if (res.code === 200) {
      cdnList.value = res.data || [];
    } else {
      message.error(res.message || '获取CDN列表失败');
    }
  } catch (error) {
    message.error('请求CDN列表出错');
    console.error(error);
  } finally {
    cdnLoading.value = false;
  }
};

// 打开新增/编辑弹窗
const openCdnModal = (record = null, index = -1) => {
  if (record) {
    isEditingCdn.value = true;
    currentEditIndex.value = index;
    currentCdnForm.value = {
      name: record.name || '',
      cnameText: (record.cname_domain || []).join('\n'),
      ipText: (record.ip_cidr || []).join('\n')
    };
  } else {
    isEditingCdn.value = false;
    currentEditIndex.value = -1;
    currentCdnForm.value = { name: '', cnameText: '', ipText: '' };
  }
  cdnModalVisible.value = true;
};

// 提交本地编辑
const submitCdnModal = () => {
  if (!currentCdnForm.value.name.trim()) {
    message.warning('请输入CDN名称');
    return;
  }
  
  const cname_domain = currentCdnForm.value.cnameText.split('\n').map(s => s.trim()).filter(s => s);
  const ip_cidr = currentCdnForm.value.ipText.split('\n').map(s => s.trim()).filter(s => s);
  
  const newItem = {
    name: currentCdnForm.value.name.trim(),
    cname_domain,
    ip_cidr
  };
  
  if (isEditingCdn.value && currentEditIndex.value > -1) {
    cdnList.value.splice(currentEditIndex.value, 1, newItem);
  } else {
    cdnList.value.push(newItem);
  }
  
  cdnModalVisible.value = false;
  message.info('本地修改成功，请记得点击【保存全量更改到服务器】');
};

// 删除单条 CDN 记录
const deleteCdnItem = (index) => {
  cdnList.value.splice(index, 1);
  message.info('本地删除成功，请记得点击【保存全量更改到服务器】');
};

// 保存全量数据到服务器
const saveCdnData = async () => {
  cdnSaveLoading.value = true;
  try {
    const res = await request.post('/api/cdn_dict/save', {
      data: cdnList.value
    });
    if (res.code === 200) {
      message.success('全量保存成功！');
      fetchCdnList(); // 重新拉取确认
    } else {
      message.error(res.message || '保存失败');
    }
  } catch (error) {
    message.error('请求保存出错');
    console.error(error);
  } finally {
    cdnSaveLoading.value = false;
  }
};

// CDN 一键导入
const handleCdnImport = (options) => {
  const { file, onSuccess, onError } = options;
  const reader = new FileReader();
  reader.onload = (e) => {
    try {
      const importedData = JSON.parse(e.target.result);
      if (Array.isArray(importedData)) {
        cdnList.value = [...cdnList.value, ...importedData];
        message.success(`成功导入 ${importedData.length} 条数据，请确认后点击【保存全量更改到服务器】`);
        onSuccess(null, file);
      } else {
        message.error('文件格式错误，应为 JSON 数组');
        onError(new Error('Format error'));
      }
    } catch (err) {
      message.error('解析 JSON 失败');
      onError(err);
    }
  };
  reader.onerror = (err) => {
    message.error('读取文件失败');
    onError(err);
  };
  reader.readAsText(file);
};

// ======================= 安全策略管理逻辑 =======================
const securityForm = ref({ blackIpsText: '', forbiddenDomainsText: '' });
const securityLoading = ref(false);
const securitySaveLoading = ref(false);

const fetchSecurityPolicy = async () => {
  securityLoading.value = true;
  try {
    const res = await request.get('/api/system_config/security_policy');
    if (res.code === 200) {
      securityForm.value.blackIpsText = (res.data.black_ips || []).join('\n');
      securityForm.value.forbiddenDomainsText = (res.data.forbidden_domains || []).join('\n');
    } else {
      message.error(res.message || '获取安全策略失败');
    }
  } catch (error) {
    message.error('请求安全策略出错');
    console.error(error);
  } finally {
    securityLoading.value = false;
  }
};

const saveSecurityPolicy = async () => {
  securitySaveLoading.value = true;
  try {
    const black_ips = securityForm.value.blackIpsText.split('\n').map(s => s.trim()).filter(s => s);
    const forbidden_domains = securityForm.value.forbiddenDomainsText.split('\n').map(s => s.trim()).filter(s => s);

    const res = await request.post('/api/system_config/security_policy', {
      black_ips,
      forbidden_domains
    });
    
    if (res.code === 200) {
      message.success('安全策略更新成功！');
      fetchSecurityPolicy(); // 重新拉取确认
    } else {
      message.error(res.message || '保存失败');
    }
  } catch (error) {
    message.error('请求保存安全策略出错');
    console.error(error);
  } finally {
    securitySaveLoading.value = false;
  }
};

// ======================= 性能配置管理逻辑 =======================
const performanceForm = reactive({});
const performanceOptions = ref([]);
const performanceMaxConcurrency = ref(2);
const performanceCpuCapacity = ref(1);
const performanceLoading = ref(false);
const performanceSaveLoading = ref(false);
const originalSyslogRetentionDays = ref(30);

const performanceGroups = computed(() => {
  const groups = [];
  const groupMap = {};
  performanceOptions.value.forEach(option => {
    if (!groupMap[option.group]) {
      groupMap[option.group] = { name: option.group, options: [] };
      groups.push(groupMap[option.group]);
    }
    groupMap[option.group].options.push(option);
  });
  return groups;
});

const fetchPerformanceConfig = async () => {
  performanceLoading.value = true;
  try {
    const res = await request.get('/api/system_config/performance');
    if (res.code === 200) {
      performanceOptions.value = res.data.options || [];
      performanceOptions.value.forEach(option => {
        performanceForm[option.key] = option.value;
      });
      originalSyslogRetentionDays.value = res.data.syslog_retention_days || 30;
      performanceMaxConcurrency.value = res.data.max_celery_concurrency || 2;
      performanceCpuCapacity.value = res.data.cpu_capacity || 1;
    } else {
      message.error(res.message || '获取性能配置失败');
    }
  } catch (error) {
    message.error('请求性能配置出错');
    console.error(error);
  } finally {
    performanceLoading.value = false;
  }
};

const persistPerformanceConfig = async () => {
  performanceSaveLoading.value = true;
  try {
    const [res, dnsRes] = await Promise.all([
      request.post('/api/system_config/performance', { ...performanceForm }),
      request.post('/api/system_config/general', {
        domain_brute_concurrent: generalForm.value.domain_brute_concurrent,
        alt_dns_concurrent: generalForm.value.alt_dns_concurrent
      })
    ]);
    
    if (res.code === 200 && dnsRes.code === 200) {
      message.success(`${res.message || '性能配置更新成功'}；域名爆破并发已更新`);
      await fetchPerformanceConfig();
    } else {
      message.error(res.message || dnsRes.message || '保存失败');
    }
  } catch (error) {
    message.error('请求保存性能配置出错');
    console.error(error);
  } finally {
    performanceSaveLoading.value = false;
  }
};

const savePerformanceConfig = () => {
  const newDays = Number(performanceForm.syslog_retention_days || 30);
  if (newDays < originalSyslogRetentionDays.value) {
    Modal.confirm({
      title: '确认缩短页面日志保留时间',
      content: `保留时间将从 ${originalSyslogRetentionDays.value} 天缩短为 ${newDays} 天，保存后会立即删除超过 ${newDays} 天的系统日志和任务日志，且无法恢复。`,
      okText: '确认保存并清理',
      cancelText: '取消',
      okType: 'danger',
      onOk: persistPerformanceConfig
    });
    return;
  }
  return persistPerformanceConfig();
};

// ======================= 弱口令字典管理逻辑 =======================
// (Moved bruteLoading and bruteDictList to the top to avoid TDZ)

const fetchBruteDictList = async () => {
  bruteLoading.value = true;
  try {
    const res = await request.get('/api/brute_dict/list');
    if (res.code === 200) {
      bruteDictList.value = res.data || [];
    } else {
      message.error(res.message || '获取弱口令字典列表失败');
    }
  } catch (error) {
    message.error('请求弱口令字典列表出错');
    console.error(error);
  } finally {
    bruteLoading.value = false;
  }
};

onMounted(() => {
  fetchDictList();
  fetchBruteDictList();
  fetchCdnList();
  fetchSecurityPolicy();
  fetchPerformanceConfig();
  fetchGeneralConfig();
});
</script>

<style scoped>
.setting-help-icon {
  margin-left: 6px;
  color: #8c8c8c;
  cursor: help;
}
.wih-rule-option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 36px;
  padding: 6px 10px;
  border: 1px solid #f0f0f0;
  border-radius: 4px;
  background: #fafafa;
}
.wih-rule-editor {
  overflow: hidden;
  border: 1px solid #d9d9d9;
  border-radius: 4px;
  text-align: left;
}
</style>
