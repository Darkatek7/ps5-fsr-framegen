// SPDX-License-Identifier: GPL-3.0-or-later
// Standalone Vulkan graphics and compute workloads with CPU-verified output.
#define _POSIX_C_SOURCE 200809L
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <vulkan/vulkan.h>

#define WIDTH 1024
#define LANE_COUNT 64
#define WORDS (WIDTH * WIDTH)
#define ITERATIONS 21

#define FAIL(...) do { fprintf(stderr, __VA_ARGS__); fputc('\n', stderr); exit(1); } while (0)
#define VK(call) do { VkResult vk_status = (call); if (vk_status != VK_SUCCESS) FAIL("%s: %d", #call, vk_status); } while (0)

enum Mode { SERIAL, SAME_QUEUE, SPLIT_SERIAL, SPLIT_QUEUES, MODE_COUNT };
static const char *mode_names[] = {"one, serial", "one, independent", "two, serial", "two, independent"};

struct Job {
    VkBuffer buffer;
    VkDeviceMemory memory;
    uint32_t *output;
    VkDescriptorSet set;
    VkCommandPool commands;
    VkCommandBuffer cmd;
    VkQueryPool queries;
    VkFence fence;
    uint32_t timestamp_bits;
};

struct Device {
    VkPhysicalDevice physical;
    VkPhysicalDeviceProperties properties;
    uint32_t graphics_family;
    uint32_t compute_family;
    uint32_t compute_index;
    uint32_t graphics_bits;
    uint32_t compute_bits;
};

struct Sample {
    double total_ms;
    double graphics_ms;
    double compute_ms;
};

static void *allocate(size_t count, size_t size) {
    void *result = calloc(count, size);
    if (!result) FAIL("Out of memory");
    return result;
}

static struct Device select_device(VkInstance instance) {
    uint32_t count = 0;
    VK(vkEnumeratePhysicalDevices(instance, &count, NULL));
    if (!count) FAIL("No Vulkan device found");
    VkPhysicalDevice *devices = allocate(count, sizeof(*devices));
    VK(vkEnumeratePhysicalDevices(instance, &count, devices));
    struct Device best = {0};
    int best_score = 0;
    for (uint32_t i = 0; i < count; ++i) {
        struct Device candidate = {.physical = devices[i]};
        vkGetPhysicalDeviceProperties(candidate.physical, &candidate.properties);
        VkPhysicalDeviceFeatures features;
        vkGetPhysicalDeviceFeatures(candidate.physical, &features);
        if (!features.fragmentStoresAndAtomics) continue;

        uint32_t family_count = 0;
        vkGetPhysicalDeviceQueueFamilyProperties(candidate.physical, &family_count, NULL);
        VkQueueFamilyProperties *families = allocate(family_count, sizeof(*families));
        vkGetPhysicalDeviceQueueFamilyProperties(candidate.physical, &family_count, families);
        const VkQueueFlags universal = VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT;
        uint32_t graphics = UINT32_MAX;
        uint32_t dedicated = UINT32_MAX;
        for (uint32_t family = 0; family < family_count; ++family) {
            if (!families[family].timestampValidBits) continue;
            VkQueueFlags flags = families[family].queueFlags;
            if ((flags & universal) == universal &&
                (graphics == UINT32_MAX || families[family].queueCount > families[graphics].queueCount)) {
                graphics = family;
            }
            if ((flags & universal) == VK_QUEUE_COMPUTE_BIT) dedicated = family;
        }
        if (graphics != UINT32_MAX) {
            candidate.graphics_family = graphics;
            candidate.graphics_bits = families[graphics].timestampValidBits;
            candidate.compute_family = graphics;
            candidate.compute_index = families[graphics].queueCount > 1 ? 1 : 0;
            if (dedicated != UINT32_MAX) {
                candidate.compute_family = dedicated;
                candidate.compute_index = 0;
            } else if (!candidate.compute_index) {
                for (uint32_t family = 0; family < family_count; ++family) {
                    if (family != graphics && families[family].timestampValidBits &&
                        (families[family].queueFlags & VK_QUEUE_COMPUTE_BIT)) {
                        candidate.compute_family = family;
                        break;
                    }
                }
            }
            candidate.compute_bits = families[candidate.compute_family].timestampValidBits;
            int score = candidate.properties.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU ? 1 : 3;
            score += candidate.compute_family != graphics || candidate.compute_index != 0;
            if (score > best_score) {
                best = candidate;
                best_score = score;
            }
        }
        free(families);
    }
    free(devices);
    if (!best.physical) FAIL("Need fragment stores and timestamped Vulkan graphics/compute");
    return best;
}

static struct Job create_job(VkDevice device, const struct Device *gpu, VkDescriptorPool descriptors,
                             VkDescriptorSetLayout layout, VkBool32 compute) {
    struct Job job = {0};
    const VkDeviceSize size = WORDS * sizeof(uint32_t);
    const uint32_t families[] = {gpu->graphics_family, gpu->compute_family};
    VkBufferCreateInfo buffer = {
        .sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size = size,
        .usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, .sharingMode = VK_SHARING_MODE_EXCLUSIVE
    };
    if (compute && families[0] != families[1]) {
        buffer.sharingMode = VK_SHARING_MODE_CONCURRENT;
        buffer.queueFamilyIndexCount = 2;
        buffer.pQueueFamilyIndices = families;
    }
    VK(vkCreateBuffer(device, &buffer, NULL, &job.buffer));
    VkMemoryRequirements requirements;
    vkGetBufferMemoryRequirements(device, job.buffer, &requirements);
    VkPhysicalDeviceMemoryProperties memory;
    vkGetPhysicalDeviceMemoryProperties(gpu->physical, &memory);
    const VkMemoryPropertyFlags coherent = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    uint32_t type = 0;
    while (type < memory.memoryTypeCount) {
        if ((requirements.memoryTypeBits & (1u << type)) &&
            (memory.memoryTypes[type].propertyFlags & coherent) == coherent) break;
        ++type;
    }
    if (type == memory.memoryTypeCount) FAIL("No host-visible coherent storage buffer memory");
    VkMemoryAllocateInfo allocation = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .allocationSize = requirements.size, .memoryTypeIndex = type
    };
    VK(vkAllocateMemory(device, &allocation, NULL, &job.memory));
    VK(vkBindBufferMemory(device, job.buffer, job.memory, 0));
    void *mapped;
    VK(vkMapMemory(device, job.memory, 0, size, 0, &mapped));
    job.output = mapped;

    VkDescriptorSetAllocateInfo set = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, .descriptorPool = descriptors,
        .descriptorSetCount = 1, .pSetLayouts = &layout
    };
    VK(vkAllocateDescriptorSets(device, &set, &job.set));
    VkDescriptorBufferInfo range = {.buffer = job.buffer, .range = size};
    VkWriteDescriptorSet write = {
        .sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, .dstSet = job.set, .descriptorCount = 1,
        .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, .pBufferInfo = &range
    };
    vkUpdateDescriptorSets(device, 1, &write, 0, NULL);

    VkQueryPoolCreateInfo query = {
        .sType = VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO, .queryType = VK_QUERY_TYPE_TIMESTAMP, .queryCount = 2
    };
    VK(vkCreateQueryPool(device, &query, NULL, &job.queries));
    VkFenceCreateInfo fence = {.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    VK(vkCreateFence(device, &fence, NULL, &job.fence));
    return job;
}

static struct Job place_job(VkDevice device, struct Job job, uint32_t family, uint32_t timestamp_bits) {
    VkCommandPoolCreateInfo pool = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, .queueFamilyIndex = family
    };
    VK(vkCreateCommandPool(device, &pool, NULL, &job.commands));
    VkCommandBufferAllocateInfo command = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, .commandPool = job.commands, .commandBufferCount = 1
    };
    VK(vkAllocateCommandBuffers(device, &command, &job.cmd));
    job.timestamp_bits = timestamp_bits;
    return job;
}

static void destroy_job(VkDevice device, const struct Job *job) {
    vkDestroyCommandPool(device, job->commands, NULL);
    vkDestroyFence(device, job->fence, NULL);
    vkDestroyQueryPool(device, job->queries, NULL);
    vkUnmapMemory(device, job->memory);
    vkDestroyBuffer(device, job->buffer, NULL);
    vkFreeMemory(device, job->memory, NULL);
}

static VkPipelineShaderStageCreateInfo load_shader(VkDevice device, const char *path, VkShaderStageFlagBits stage) {
    FILE *file = fopen(path, "rb");
    if (!file || fseek(file, 0, SEEK_END)) FAIL("Cannot open %s", path);
    long length = ftell(file);
    if (length <= 0 || length % 4 || fseek(file, 0, SEEK_SET)) FAIL("Invalid SPIR-V size in %s", path);
    uint32_t *code = allocate((size_t)length, 1);
    if (fread(code, 1, (size_t)length, file) != (size_t)length) FAIL("Cannot read %s", path);
    fclose(file);
    VkShaderModuleCreateInfo module = {
        .sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, .codeSize = (size_t)length, .pCode = code
    };
    VkPipelineShaderStageCreateInfo shader = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, .stage = stage, .pName = "main"
    };
    VK(vkCreateShaderModule(device, &module, NULL, &shader.module));
    free(code);
    return shader;
}

static VkPipeline make_graphics(VkDevice device, VkRenderPass pass, VkPipelineLayout layout,
                                VkPipelineShaderStageCreateInfo *shaders) {
    VkPipelineVertexInputStateCreateInfo vertex = {.sType = VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
    VkPipelineInputAssemblyStateCreateInfo assembly = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO, .topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST
    };
    VkViewport viewport = {.width = WIDTH, .height = WIDTH, .maxDepth = 1.0f};
    VkRect2D rect = {.extent = {WIDTH, WIDTH}};
    VkPipelineViewportStateCreateInfo view = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO,
        .viewportCount = 1, .pViewports = &viewport, .scissorCount = 1, .pScissors = &rect
    };
    VkPipelineRasterizationStateCreateInfo raster = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO,
        .polygonMode = VK_POLYGON_MODE_FILL, .lineWidth = 1.0f
    };
    VkPipelineMultisampleStateCreateInfo multisample = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO, .rasterizationSamples = VK_SAMPLE_COUNT_1_BIT
    };
    VkPipelineColorBlendStateCreateInfo blend = {.sType = VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO};
    VkGraphicsPipelineCreateInfo pipeline = {
        .sType = VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO, .stageCount = 2, .pStages = shaders,
        .pVertexInputState = &vertex, .pInputAssemblyState = &assembly, .pViewportState = &view,
        .pRasterizationState = &raster, .pMultisampleState = &multisample, .pColorBlendState = &blend,
        .layout = layout, .renderPass = pass
    };
    VkPipeline result;
    VK(vkCreateGraphicsPipelines(device, VK_NULL_HANDLE, 1, &pipeline, NULL, &result));
    return result;
}

static void record(const struct Job *job, VkPipelineLayout layout, VkPipeline pipeline,
                   VkRenderPass render_pass, VkFramebuffer framebuffer) {
    VkCommandBuffer cmd = job->cmd;
    VkCommandBufferBeginInfo begin = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    VK(vkBeginCommandBuffer(cmd, &begin));
    vkCmdResetQueryPool(cmd, job->queries, 0, 2);
    vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, job->queries, 0);
    VkPipelineBindPoint binding = render_pass ? VK_PIPELINE_BIND_POINT_GRAPHICS : VK_PIPELINE_BIND_POINT_COMPUTE;
    vkCmdBindPipeline(cmd, binding, pipeline);
    vkCmdBindDescriptorSets(cmd, binding, layout, 0, 1, &job->set, 0, NULL);
    if (render_pass) {
        VkRenderPassBeginInfo render = {
            .sType = VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO, .renderPass = render_pass,
            .framebuffer = framebuffer, .renderArea.extent = {WIDTH, WIDTH}
        };
        vkCmdBeginRenderPass(cmd, &render, VK_SUBPASS_CONTENTS_INLINE);
        vkCmdDraw(cmd, 3, 1, 0, 0);
        vkCmdEndRenderPass(cmd);
    } else {
        vkCmdDispatch(cmd, WORDS / LANE_COUNT, 1, 1);
    }
    vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, job->queries, 1);
    VkMemoryBarrier readback = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER,
        .srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT, .dstAccessMask = VK_ACCESS_HOST_READ_BIT
    };
    vkCmdPipelineBarrier(cmd, render_pass ? VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT : VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                         VK_PIPELINE_STAGE_HOST_BIT, 0, 1, &readback, 0, NULL, 0, NULL);
    VK(vkEndCommandBuffer(cmd));
}

static uint64_t host_ns(void) {
    struct timespec time;
    if (clock_gettime(CLOCK_MONOTONIC, &time)) FAIL("Cannot read the monotonic clock");
    return (uint64_t)time.tv_sec * UINT64_C(1000000000) + (uint64_t)time.tv_nsec;
}

static double gpu_ms(VkDevice device, const struct Job *job, double ns_per_tick) {
    uint64_t ticks[2];
    VK(vkGetQueryPoolResults(device, job->queries, 0, 2, sizeof(ticks), ticks, sizeof(*ticks), VK_QUERY_RESULT_64_BIT));
    uint64_t elapsed = ticks[1] - ticks[0];
    if (job->timestamp_bits < 64) elapsed &= (UINT64_C(1) << job->timestamp_bits) - 1;
    return elapsed * ns_per_tick / 1e6;
}

static struct Sample measure(VkDevice device, const struct Job *graphics, const struct Job *compute,
                             VkQueue graphics_queue, VkQueue compute_queue, VkSemaphore graphics_done,
                             double ns_per_tick) {
    const VkPipelineStageFlags wait_stage = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
    const uint32_t serial = graphics_done != VK_NULL_HANDLE;
    VkSubmitInfo render = {
        .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
        .commandBufferCount = 1, .pCommandBuffers = &graphics->cmd,
        .signalSemaphoreCount = serial, .pSignalSemaphores = &graphics_done
    };
    VkSubmitInfo dispatch = {
        .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
        .waitSemaphoreCount = serial, .pWaitSemaphores = &graphics_done, .pWaitDstStageMask = &wait_stage,
        .commandBufferCount = 1, .pCommandBuffers = &compute->cmd
    };
    const VkFence fences[] = {graphics->fence, compute->fence};
    VK(vkResetFences(device, 2, fences));
    uint64_t before = host_ns();
    VK(vkQueueSubmit(graphics_queue, 1, &render, fences[0]));
    VK(vkQueueSubmit(compute_queue, 1, &dispatch, fences[1]));
    VK(vkWaitForFences(device, 2, fences, VK_TRUE, UINT64_C(15000000000)));
    uint64_t after = host_ns();
    return (struct Sample){
        (after - before) / 1e6, gpu_ms(device, graphics, ns_per_tick), gpu_ms(device, compute, ns_per_tick)
    };
}

static uint32_t *make_reference(uint32_t seed, uint32_t rounds) {
    uint32_t *reference = allocate(WORDS, sizeof(*reference));
    for (uint32_t i = 0; i < WORDS; ++i) {
        uint32_t value = i ^ seed;
        for (uint32_t round = 0; round < rounds; ++round) {
            value = (value ^ (value >> 16)) * UINT32_C(0x7feb352d) + round;
        }
        reference[i] = value;
    }
    return reference;
}

static void verify(const struct Job *job, const uint32_t *reference, const char *mode, const char *stage) {
    for (uint32_t i = 0; i < WORDS; ++i) {
        if (job->output[i] != reference[i]) {
            FAIL("%s, %s: word %" PRIu32 " is %08" PRIx32 ", expected %08" PRIx32,
                 mode, stage, i, job->output[i], reference[i]);
        }
    }
}

static int compare_double(const void *a, const void *b) {
    double left = *(const double *)a;
    double right = *(const double *)b;
    return (left > right) - (left < right);
}

static void report(const struct Sample *samples, const char *name) {
    double total[ITERATIONS], graphics[ITERATIONS], compute[ITERATIONS];
    for (unsigned i = 0; i < ITERATIONS; ++i) {
        total[i] = samples[i].total_ms;
        graphics[i] = samples[i].graphics_ms;
        compute[i] = samples[i].compute_ms;
    }
    qsort(total, ITERATIONS, sizeof(*total), compare_double);
    qsort(graphics, ITERATIONS, sizeof(*graphics), compare_double);
    qsort(compute, ITERATIONS, sizeof(*compute), compare_double);
    const unsigned p95 = (95 * ITERATIONS + 99) / 100 - 1;
    printf("%-16s total %7.3f ms (p95 %7.3f), graphics %7.3f ms, compute %7.3f ms\n", name,
           total[ITERATIONS / 2], total[p95], graphics[ITERATIONS / 2], compute[ITERATIONS / 2]);
}

// Pair CPU elapsed times from the same round. Timestamps from different queues
// cannot be subtracted here. A lower elapsed time alone does not prove overlap.
static void compare_modes(const struct Sample samples[][ITERATIONS], enum Mode base, enum Mode other) {
    double saved[ITERATIONS];
    unsigned wins = 0;
    for (unsigned i = 0; i < ITERATIONS; ++i) {
        saved[i] = samples[base][i].total_ms - samples[other][i].total_ms;
        if (saved[i] > 0) ++wins;
    }
    qsort(saved, ITERATIONS, sizeof(*saved), compare_double);
    printf("%s minus %s: median %+.3f ms, second faster in %u/%d rounds\n",
           mode_names[base], mode_names[other], saved[ITERATIONS / 2], wins, ITERATIONS);
}

int main(int argc, char **argv) {
    VkBool32 require_split = VK_FALSE;
    uint32_t rounds = 32;
    if (argc < 4) FAIL("Expected vertex, fragment and compute shader paths");
    for (int i = 4; i < argc; i++) {
        if (!strcmp(argv[i], "--require-split")) require_split = VK_TRUE;
        else if (!strcmp(argv[i], "--compute-rounds") && i + 1 < argc) {
            char *end;
            long value = strtol(argv[++i], &end, 10);
            if (*end || value < 1 || value > 256) FAIL("Expected 1..256 compute rounds");
            rounds = (uint32_t)value;
        } else FAIL("Usage: %s <vertex.spv> <fragment.spv> <compute.spv> [--require-split] [--compute-rounds N]", argv[0]);
    }
    printf("Work per pixel: 8 graphics rounds, %u compute rounds\n", rounds);
    VkApplicationInfo application = {.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO, .apiVersion = VK_API_VERSION_1_0};
    VkInstanceCreateInfo instance_info = {.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, .pApplicationInfo = &application};
    VkInstance instance;
    VK(vkCreateInstance(&instance_info, NULL, &instance));
    struct Device gpu = select_device(instance);
    VkBool32 distinct_family = gpu.graphics_family != gpu.compute_family;
    VkBool32 split = distinct_family || gpu.compute_index;
    printf("%s (%s)\n", gpu.properties.deviceName,
           gpu.properties.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU ? "CPU Vulkan device" : "Vulkan device");
    printf("Graphics family %" PRIu32 " queue 0", gpu.graphics_family);
    if (split) printf(", compute family %" PRIu32 " queue %" PRIu32, gpu.compute_family, gpu.compute_index);
    putchar('\n');
    if (require_split && !split) {
        vkDestroyInstance(instance, NULL);
        FAIL("--require-split needs a second timestamped compute queue");
    }

    const float priority[] = {1.0f, 1.0f};
    VkDeviceQueueCreateInfo queues[] = {
        {.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, .queueFamilyIndex = gpu.graphics_family,
         .queueCount = 1 + gpu.compute_index, .pQueuePriorities = priority},
        {.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, .queueFamilyIndex = gpu.compute_family,
         .queueCount = 1, .pQueuePriorities = priority}
    };
    VkPhysicalDeviceFeatures features = {.fragmentStoresAndAtomics = VK_TRUE};
    VkDeviceCreateInfo device_info = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
        .queueCreateInfoCount = 1 + distinct_family, .pQueueCreateInfos = queues, .pEnabledFeatures = &features
    };
    VkDevice device;
    VK(vkCreateDevice(gpu.physical, &device_info, NULL, &device));
    VkQueue universal, alternate = VK_NULL_HANDLE;
    vkGetDeviceQueue(device, gpu.graphics_family, 0, &universal);
    if (split) vkGetDeviceQueue(device, gpu.compute_family, gpu.compute_index, &alternate);

    VkDescriptorSetLayoutBinding binding = {
        .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, .descriptorCount = 1,
        .stageFlags = VK_SHADER_STAGE_FRAGMENT_BIT | VK_SHADER_STAGE_COMPUTE_BIT
    };
    VkDescriptorSetLayoutCreateInfo layout_info = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, .bindingCount = 1, .pBindings = &binding
    };
    VkDescriptorSetLayout descriptors;
    VK(vkCreateDescriptorSetLayout(device, &layout_info, NULL, &descriptors));
    VkPipelineLayoutCreateInfo pipeline_info = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, .setLayoutCount = 1, .pSetLayouts = &descriptors
    };
    VkPipelineLayout layout;
    VK(vkCreatePipelineLayout(device, &pipeline_info, NULL, &layout));
    VkDescriptorPoolSize size = {.type = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, .descriptorCount = 2};
    VkDescriptorPoolCreateInfo pool = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, .maxSets = 2, .poolSizeCount = 1, .pPoolSizes = &size
    };
    VkDescriptorPool descriptor_pool;
    VK(vkCreateDescriptorPool(device, &pool, NULL, &descriptor_pool));
    struct Job graphics = create_job(device, &gpu, descriptor_pool, descriptors, VK_FALSE);
    graphics = place_job(device, graphics, gpu.graphics_family, gpu.graphics_bits);
    struct Job compute = create_job(device, &gpu, descriptor_pool, descriptors, VK_TRUE);
    compute = place_job(device, compute, gpu.graphics_family, gpu.graphics_bits);
    struct Job dedicated = {0};
    if (distinct_family) dedicated = place_job(device, compute, gpu.compute_family, gpu.compute_bits);

    VkSubpassDescription subpass = {.pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS};
    VkRenderPassCreateInfo render_info = {
        .sType = VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO, .subpassCount = 1, .pSubpasses = &subpass
    };
    VkRenderPass render_pass;
    VK(vkCreateRenderPass(device, &render_info, NULL, &render_pass));
    VkFramebufferCreateInfo frame_info = {
        .sType = VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO, .renderPass = render_pass,
        .width = WIDTH, .height = WIDTH, .layers = 1
    };
    VkFramebuffer framebuffer;
    VK(vkCreateFramebuffer(device, &frame_info, NULL, &framebuffer));
    VkPipelineShaderStageCreateInfo draw[] = {
        load_shader(device, argv[1], VK_SHADER_STAGE_VERTEX_BIT),
        load_shader(device, argv[2], VK_SHADER_STAGE_FRAGMENT_BIT)
    };
    VkPipeline graphics_pipeline = make_graphics(device, render_pass, layout, draw);
    VkComputePipelineCreateInfo compute_info = {
        .sType = VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO, .layout = layout,
        .stage = load_shader(device, argv[3], VK_SHADER_STAGE_COMPUTE_BIT)
    };
    const VkSpecializationMapEntry entry = {.constantID = 0, .offset = 0, .size = sizeof rounds};
    const VkSpecializationInfo load = {
        .mapEntryCount = 1, .pMapEntries = &entry, .dataSize = sizeof rounds, .pData = &rounds
    };
    compute_info.stage.pSpecializationInfo = &load;
    VkPipeline compute_pipeline;
    VK(vkCreateComputePipelines(device, VK_NULL_HANDLE, 1, &compute_info, NULL, &compute_pipeline));
    vkDestroyShaderModule(device, draw[0].module, NULL);
    vkDestroyShaderModule(device, draw[1].module, NULL);
    vkDestroyShaderModule(device, compute_info.stage.module, NULL);

    record(&graphics, layout, graphics_pipeline, render_pass, framebuffer);
    record(&compute, layout, compute_pipeline, VK_NULL_HANDLE, VK_NULL_HANDLE);
    if (distinct_family) record(&dedicated, layout, compute_pipeline, VK_NULL_HANDLE, VK_NULL_HANDLE);

    VkSemaphoreCreateInfo semaphore = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
    VkSemaphore graphics_done;
    VK(vkCreateSemaphore(device, &semaphore, NULL, &graphics_done));
    uint32_t *graphics_reference = make_reference(UINT32_C(0x12345678), 8);
    uint32_t *compute_reference = make_reference(UINT32_C(0xabcdef01), rounds);
    struct Sample samples[MODE_COUNT][ITERATIONS];
    const unsigned mode_count = split ? MODE_COUNT : SPLIT_SERIAL;
    // Warm up each mode, then rotate the order to spread cache and clock effects across modes.
    for (unsigned round = 0; round <= ITERATIONS; ++round) {
        for (unsigned offset = 0; offset < mode_count; ++offset) {
            enum Mode mode = (round + offset) % mode_count;
            const int use_split = mode == SPLIT_SERIAL || mode == SPLIT_QUEUES;
            const int serial = mode == SERIAL || mode == SPLIT_SERIAL;
            const struct Job *task = use_split && distinct_family ? &dedicated : &compute;
            VkQueue queue = use_split ? alternate : universal;
            for (size_t i = 0; i < WORDS; ++i) {
                graphics.output[i] = ~graphics_reference[i];
                compute.output[i] = ~compute_reference[i];
            }
            struct Sample sample = measure(device, &graphics, task, universal, queue,
                                           serial ? graphics_done : VK_NULL_HANDLE,
                                           gpu.properties.limits.timestampPeriod);
            verify(&graphics, graphics_reference, mode_names[mode], "graphics");
            verify(task, compute_reference, mode_names[mode], "compute");
            if (round) samples[mode][round - 1] = sample;
        }
    }
    printf("PASS: %d graphics words and %d compute words checked per run\n", WORDS, WORDS);
    printf("Median of %d runs per mode, total p95 in parentheses\n", ITERATIONS);
    for (unsigned mode = 0; mode < mode_count; ++mode) report(samples[mode], mode_names[mode]);
    compare_modes(samples, SERIAL, SAME_QUEUE);
    if (split) {
        compare_modes(samples, SPLIT_SERIAL, SPLIT_QUEUES);
        compare_modes(samples, SAME_QUEUE, SPLIT_QUEUES);
    } else {
        puts("separate queues: skipped (no second timestamped compute queue)");
    }
    if (gpu.properties.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU)
        puts("Software device: correctness only. No hardware overlap measurement.");

    free(compute_reference);
    free(graphics_reference);
    vkDestroySemaphore(device, graphics_done, NULL);
    if (distinct_family) vkDestroyCommandPool(device, dedicated.commands, NULL);
    destroy_job(device, &compute);
    destroy_job(device, &graphics);
    vkDestroyPipeline(device, compute_pipeline, NULL);
    vkDestroyPipeline(device, graphics_pipeline, NULL);
    vkDestroyFramebuffer(device, framebuffer, NULL);
    vkDestroyRenderPass(device, render_pass, NULL);
    vkDestroyDescriptorPool(device, descriptor_pool, NULL);
    vkDestroyPipelineLayout(device, layout, NULL);
    vkDestroyDescriptorSetLayout(device, descriptors, NULL);
    vkDestroyDevice(device, NULL);
    vkDestroyInstance(instance, NULL);
    return 0;
}
